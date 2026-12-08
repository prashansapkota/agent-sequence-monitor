"""The live AGT hook (``seqmon.adapters.agt_live``).

Two groups:

1. Logic tests with a STAND-IN result type (``StandInResult``) and plain
   request objects. They are NOT AGT; they run under the project ``.venv``
   (no pydantic) and pin the hook's own behaviour.
2. Real-AGT tests: AGT's own ``CompositeInterceptor``, ``PolicyInterceptor``,
   ``GovernancePolicy``, ``ExecutionContext``, ``ToolCallRequest`` and
   ``ToolCallResult`` from the checkout (``load_agt_runtime``). Skipped when
   AGT or pydantic is unavailable.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

import pytest

from seqmon import SequenceMonitor, parse_policy
from seqmon.adapters import (
    AGTUnavailable,
    SeqmonInterceptor,
    ToolCallBlocked,
    ToolMapping,
    load_agt_runtime,
    require_last,
    run_tool,
)

POLICY = parse_policy({"rules": [
    {"name": "read-then-send", "type": "ordering", "before": "db.query",
     "after": "mail.send_external", "window": "10m", "response": "terminate"},
    {"name": "flood", "type": "rate", "actions": ["chat.send"], "max_calls": 3,
     "window": "5m", "response": "terminate"},
    {"name": "bulk", "type": "cumulative", "actions": ["db.query"], "threshold": 1000,
     "window": "1h", "response": "terminate"},
    {"name": "spend", "type": "cumulative", "actions": ["billing.charge"],
     "attribute": "usd", "threshold": 10, "window": "1d", "response": "pause"},
    {"name": "scope", "type": "scope", "actions": ["db.query"], "allowed": ["orders"],
     "max_outside": 1, "window": "1h", "response": "pause"},
]})
MAPPINGS = {
    "db.query": ToolMapping(resource_arg="table"),
    "billing.charge": ToolMapping(attribute_args={"usd": "amount"}),
}


@dataclass
class StandInResult:
    """NOT AGT. Same fields as AGT's ``ToolCallResult`` (v3.5.0)."""

    allowed: bool
    reason: str | None = None
    modified_arguments: dict[str, Any] | None = None
    audit_entry: dict[str, Any] | None = None


@dataclass
class Req:
    """NOT AGT. Same fields as AGT's ``ToolCallRequest`` (v3.5.0)."""

    tool_name: str
    arguments: dict[str, Any]
    call_id: str = ""
    agent_id: str = "agent"
    metadata: dict[str, Any] = field(default_factory=dict)


class Clock:
    def __init__(self) -> None:
        self.t = 1_000.0

    def __call__(self) -> float:
        return self.t


def hook(approver=None, **kw) -> tuple[SeqmonInterceptor, Clock]:
    clock = Clock()
    mon = SequenceMonitor(POLICY, log=False)
    return SeqmonInterceptor(mon, mappings=MAPPINGS, clock=clock, approver=approver,
                             result_type=StandInResult, **kw), clock


def call(h: SeqmonInterceptor, tool: str, session: str = "s", rows: float | None = None,
         **args: Any) -> tuple[bool, Any]:
    """intercept, and if allowed complete with ``rows`` as the magnitude."""
    r = Req(tool, args, metadata={"session_id": session})
    res = h.intercept(r)
    if res.allowed:
        h.complete(r, magnitude=rows)
    return res.allowed, res


def test_ordering_harm_call_is_refused_before_it_runs() -> None:
    h, clock = hook()
    assert call(h, "db.query", rows=10, table="orders")[0]
    clock.t += 60
    allowed, res = call(h, "mail.send_external")
    assert not allowed and "read-then-send" in res.reason
    assert res.audit_entry["phase"] == "pre-call"
    assert "s" in h.terminated and h.blocked_pre_call == 1
    assert not call(h, "chat.send")[0]                 # session over
    assert call(h, "chat.send", session="other")[0]    # other sessions unaffected


def test_rate_limit_refuses_the_call_that_would_exceed_it() -> None:
    h, clock = hook()
    results = []
    for _ in range(5):
        clock.t += 1
        results.append(call(h, "chat.send")[0])
    assert results == [True, True, True, False, False]


def test_result_size_rule_still_acts_after_the_call() -> None:
    """Rows are only known after the query: the tripping call runs."""
    h, clock = hook()
    assert call(h, "db.query", rows=600, table="orders")[0]
    clock.t += 1
    r = Req("db.query", {"table": "orders"}, metadata={"session_id": "s"})
    assert h.intercept(r).allowed                    # cannot know it returns 600 rows
    decision = h.complete(r, magnitude=600)
    assert decision.terminate and [v.rule for v in decision.violations] == ["bulk"]
    assert not call(h, "db.query", rows=1, table="orders")[0]


def test_declared_amount_is_checked_before_the_charge() -> None:
    h, clock = hook(approver=lambda s, v: False)
    assert call(h, "billing.charge", amount=9.5)[0]
    clock.t += 1
    allowed, res = call(h, "billing.charge", amount=0.6)       # 10.1 > 10
    assert not allowed and "escalation denied" in res.reason
    assert [e.rules for e in h.escalations] == [("spend",)]


def test_understated_declaration_is_caught_after_the_call() -> None:
    asked = []
    h, clock = hook(approver=lambda s, v: asked.append([x.rule for x in v]) or False)
    r = Req("billing.charge", {"amount": 0.01}, metadata={"session_id": "s"})
    assert h.intercept(r).allowed                       # claims one cent
    d = h.complete(r, attributes={"usd": 50.0})         # really charged $50
    assert d.approval_required and asked == [["spend"]]
    assert "s" in h.terminated


def test_approved_escalation_runs_and_is_reported_once() -> None:
    asked = []
    h, clock = hook(approver=lambda s, v: asked.append(1) or True)
    for table in ("orders", "customers", "addresses"):
        clock.t += 1
        assert call(h, "db.query", rows=1, table=table)[0]
    assert len(asked) == 1
    scope_alerts = [v for v in h.monitor.responder.history if v.rule == "scope"]
    assert len(scope_alerts) == 1
    clock.t += 1
    assert call(h, "db.query", rows=1, table="payroll")[0]   # re-armed: asks again
    assert len(asked) == 2


def test_refused_calls_are_not_counted_and_runs_are_counted_once() -> None:
    h, clock = hook()
    for _ in range(3):
        clock.t += 1
        call(h, "db.query", rows=100, table="orders")
    st = h.monitor.store.peek("s")
    assert st.total_events == 3
    assert st.window("bulk", 3600).total == 300


def test_in_flight_read_is_visible_to_a_concurrent_send() -> None:
    """The read is committed at intercept, not at completion: no TOCTOU."""
    h, clock = hook()
    read = Req("db.query", {"table": "orders"}, metadata={"session_id": "s"})
    assert h.intercept(read).allowed                  # still running
    send = Req("mail.send_external", {}, metadata={"session_id": "s"})
    assert not h.intercept(send).allowed


def test_parallel_threads_cannot_overshoot_a_rate_limit() -> None:
    h, _ = hook()
    allowed = []
    barrier = threading.Barrier(16)

    def worker() -> None:
        barrier.wait()
        allowed.append(call(h, "chat.send")[0])

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 3


def test_timestamps_come_from_the_adapter_clock_not_the_request() -> None:
    h, clock = hook()
    r = Req("chat.send", {}, metadata={"session_id": "s", "timestamp": 9e12})
    h.intercept(r)
    assert h.monitor.store.peek("s").last_timestamp == clock.t


def test_session_resolution_order_and_fallback() -> None:
    @dataclass
    class Ctx:
        session_id: str

    h, _ = hook(context=Ctx("ctx-session"))
    assert h.session_of(Req("x", {}, metadata={"session_id": "meta"})) == "ctx-session"
    h, _ = hook(session_resolver=lambda r: "resolved")
    assert h.session_of(Req("x", {}, metadata={"session_id": "meta"})) == "resolved"
    h, _ = hook()
    assert h.session_of(Req("x", {}, metadata={"session_id": "meta"})) == "meta"
    assert h.session_of(Req("x", {}, agent_id="a1")) == "a1" and h.session_fallbacks == 1
    res = h.intercept(Req("x", {}, agent_id=""))
    assert not res.allowed and "no session id" in res.reason


def test_bad_declared_values_are_ignored_not_trusted() -> None:
    h, _ = hook()
    for bad in ("5", True, float("nan"), float("inf"), None):
        r = Req("billing.charge", {"amount": bad}, metadata={"session_id": f"s{bad}"})
        assert h.intercept(r).allowed
        assert h._pending[r.metadata["seqmon_call"]].event.attributes == {}


def test_errors_fail_closed() -> None:
    clock = Clock()
    clock.t = float("nan")
    h = SeqmonInterceptor(SequenceMonitor(POLICY, log=False), clock=clock,
                          result_type=StandInResult)
    res = h.intercept(Req("chat.send", {}, metadata={"session_id": "s"}))
    assert not res.allowed and "fail closed" in res.reason and h.errors == 1


def test_complete_for_an_unknown_call_is_a_no_op() -> None:
    h, _ = hook()
    assert h.complete(Req("db.query", {}), magnitude=10**9).clean


def test_pending_and_terminated_are_bounded() -> None:
    h, _ = hook(max_pending=5, max_terminated=3)
    for i in range(10):
        h.intercept(Req("chat.send", {}, metadata={"session_id": f"p{i}"}))
    assert len(h._pending) == 5 and h.abandoned_calls == 5
    for i in range(6):
        h._terminate(f"t{i}")
    assert list(h.terminated) == ["t3", "t4", "t5"]


def test_require_last() -> None:
    h, _ = hook()

    class Chain:
        def __init__(self, members):
            self.interceptors = members

    require_last(Chain([object(), h]), h)
    with pytest.raises(ValueError):
        require_last(Chain([h, object()]), h)


def test_default_approver_denies() -> None:
    h, clock = hook()
    for table in ("a", "b"):
        clock.t += 1
        allowed, _ = call(h, "db.query", rows=1, table=table)
    assert not allowed and h.escalations[-1].approved is False


# --------------------------------------------------------------- real AGT

@pytest.fixture(scope="module")
def agt():
    try:
        return load_agt_runtime()
    except AGTUnavailable as exc:
        pytest.skip(f"real AGT not available: {exc}")


def real_chain(agt, approver=None, max_tool_calls=1000):
    base = agt.base
    policy = base.GovernancePolicy(max_tool_calls=max_tool_calls,
                                   blocked_patterns=["DROP TABLE"])
    ctx = base.ExecutionContext(agent_id="agent-1", session_id="sess-agt", policy=policy)
    clock = Clock()
    seq = SeqmonInterceptor(SequenceMonitor(POLICY, log=False), context=ctx,
                            mappings=MAPPINGS, clock=clock, approver=approver)
    chain = base.CompositeInterceptor([base.PolicyInterceptor(policy, ctx), seq])
    require_last(chain, seq)
    return chain, seq, ctx, clock


def test_real_chain_returns_agt_results_and_blocks_pre_call(agt) -> None:
    chain, seq, ctx, clock = real_chain(agt)
    req = agt.base.ToolCallRequest
    ran = []

    def tool(**kw):
        ran.append(kw)
        return {"rows": 25}

    run_tool(chain, seq, req("db.query", {"table": "orders"}, agent_id="agent-1"), tool,
             lambda out: (out["rows"], None))
    clock.t += 30
    with pytest.raises(ToolCallBlocked, match="read-then-send"):
        run_tool(chain, seq, req("mail.send_external", {"to": "x"}, agent_id="agent-1"), tool)
    assert len(ran) == 1                                   # the send never ran
    res = chain.intercept(req("chat.send", {}, agent_id="agent-1"))
    assert isinstance(res, agt.base.ToolCallResult) and not res.allowed
    assert "sess-agt" in seq.terminated                    # from ExecutionContext


def test_agt_refusal_earlier_in_the_chain_never_reaches_seqmon(agt) -> None:
    chain, seq, ctx, clock = real_chain(agt)
    req = agt.base.ToolCallRequest("db.query", {"table": "orders", "q": "DROP TABLE x"},
                                   agent_id="agent-1")
    res = chain.intercept(req)
    assert not res.allowed and "seqmon" not in (res.reason or "")
    assert seq.monitor.store.peek("sess-agt") is None      # nothing committed


def test_real_policy_interceptor_call_cap_and_seqmon_together(agt) -> None:
    chain, seq, ctx, clock = real_chain(agt, max_tool_calls=2)
    req = agt.base.ToolCallRequest
    for _ in range(2):
        clock.t += 1
        assert chain.intercept(req("chat.send", {}, agent_id="agent-1")).allowed
        ctx.call_count += 1                       # what AGT's adapters do after a call
    res = chain.intercept(req("chat.send", {}, agent_id="agent-1"))
    assert not res.allowed and "seqmon" not in (res.reason or "")


def test_real_result_size_rule_acts_post_call(agt) -> None:
    chain, seq, ctx, clock = real_chain(agt)
    req = agt.base.ToolCallRequest
    out = run_tool(chain, seq, req("db.query", {"table": "orders"}, agent_id="agent-1"),
                   lambda **kw: {"rows": 1500}, lambda o: (o["rows"], None))
    assert out == {"rows": 1500}                  # it ran: rows unknown until it returned
    assert not chain.intercept(req("db.query", {"table": "orders"}, agent_id="agent-1")).allowed
