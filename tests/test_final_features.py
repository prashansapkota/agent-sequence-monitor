"""Features added for the final report (2026-12-08).

- rule filters: ``resources`` / ``exclude_resources`` / ``agents`` /
  ``exclude_agents`` (globs);
- correlation keys: ``key: agent | principal | global`` (cross-session state,
  alerts per session);
- ``group_by: resource`` for rate and cumulative rules, with a bounded number
  of groups;
- ``distinct: true`` scope rules;
- ``IncrementalEvaluator.headroom`` and the live hook's result-size bounds
  (``bounds="block" | "clamp"``, ``default_bound``) and result withholding;
- ``policies/refined.yaml`` is generated deterministically and loads.

Equivalence tests replay random traces (seeded ``random``, no hypothesis)
and check that ``precheck`` predicts ``on_action`` and that the two-phase
commit equals ``on_action`` under the refined policy.
"""

from __future__ import annotations

import random
from dataclasses import replace
from pathlib import Path

import pytest
from test_agt_live import Clock, Req, StandInResult

from seqmon import SequenceMonitor, SpecError, ToolCallEvent, load_policy, parse_policy
from seqmon.adapters import SeqmonInterceptor, ToolCallBlocked, ToolMapping, run_tool
from seqmon.state import MAX_GROUPS_PER_RULE

ROOT = Path(__file__).resolve().parents[1]


def ev(action: str, session: str = "s", t: float = 0.0, resource: str | None = None,
       magnitude: float = 0.0, agent: str = "a", principal: str | None = None) -> ToolCallEvent:
    return ToolCallEvent(action, agent, session, t, resource, magnitude, principal=principal)


def mon(*rules: dict) -> SequenceMonitor:
    return SequenceMonitor(parse_policy({"rules": list(rules)}), log=False)


def fired(m: SequenceMonitor, e: ToolCallEvent) -> list[str]:
    return [v.rule for v in m.on_action(e).violations]


# ------------------------------------------------------------------ spec


@pytest.mark.parametrize("rule, msg", [
    ({"key": "tenant"}, "unknown key"),
    ({"resources": ""}, "is empty"),
    ({"agents": []}, "is empty"),
    ({"exclude_agents": [1]}, "only strings"),
    ({"group_by": "agent"}, "unknown group_by"),
    ({"aggregate": "distinct", "group_by": "resource"}, "does not apply"),
])
def test_bad_new_fields_are_rejected(rule: dict, msg: str) -> None:
    base = {"name": "r", "type": "cumulative", "threshold": 1, "window": "1h"}
    with pytest.raises(SpecError, match=msg):
        parse_policy({"rules": [{**base, **rule}]})


def test_group_by_and_distinct_only_where_defined() -> None:
    with pytest.raises(SpecError, match="unknown field 'group_by'"):
        parse_policy({"rules": [{"name": "o", "type": "ordering", "before": "a",
                                 "after": "b", "window": "1h", "group_by": "resource"}]})
    with pytest.raises(SpecError, match="'distinct' must be true or false"):
        parse_policy({"rules": [{"name": "s", "type": "scope", "allowed": ["x"],
                                 "window": "1h", "distinct": "yes"}]})


def test_defaults_keep_the_original_rule_shape() -> None:
    rule = parse_policy({"rules": [{"name": "r", "type": "rate", "max_calls": 1,
                                    "window": "1m"}]}).rules[0]
    assert rule.key == "session" and rule.group_by is None and not rule.filtered


# ---------------------------------------------------------------- filters


def test_resource_and_agent_filters() -> None:
    m = mon({"name": "pii", "type": "cumulative", "actions": ["q"], "threshold": 10,
             "window": "1h", "resources": ["db.cust*"], "exclude_agents": ["etl-*"]})
    assert fired(m, ev("q", "s1", 0, "db.orders", 50)) == []
    assert fired(m, ev("q", "s2", 1, "db.customers", 50, agent="etl-1")) == []
    assert fired(m, ev("q", "s3", 2, None, 50)) == []          # no resource: no match
    assert fired(m, ev("q", "s4", 3, "db.customers", 50)) == ["pii"]


def test_exclude_resources_on_ordering_spares_approved_destinations() -> None:
    m = mon({"name": "x", "type": "ordering", "before": "q", "after": "send",
             "window": "1h", "exclude_resources": ["smtp/customer"]})
    m.on_action(ev("q", t=0, resource="db"))
    assert fired(m, ev("send", t=1, resource="smtp/customer")) == []
    assert fired(m, ev("send", t=2, resource="smtp/external")) == ["x"]


# ------------------------------------------------------------------- keys


def test_principal_key_correlates_sessions_and_alerts_each_session() -> None:
    m = mon({"name": "p", "type": "cumulative", "actions": ["q"], "threshold": 100,
             "window": "1h", "key": "principal"})
    out = []
    for i in range(4):
        out += [(v.rule, v.session_id) for v in
                m.on_action(ev("q", f"s{i}", i, "t", 40, principal="P")).violations]
    # 120 > 100 at s2; s3 adds to the same breach and is alerted too.
    assert out == [("p", "s2"), ("p", "s3")]
    assert fired(m, ev("q", "z", 5, "t", 40, principal="Q")) == []   # other principal


def test_principal_key_without_principal_falls_back_to_the_session() -> None:
    m = mon({"name": "p", "type": "cumulative", "actions": ["q"], "threshold": 100,
             "window": "1h", "key": "principal"})
    assert fired(m, ev("q", "a", 0, "t", 60)) == []
    assert fired(m, ev("q", "b", 1, "t", 60)) == []     # separate sessions, no principal
    assert fired(m, ev("q", "a", 2, "t", 60)) == ["p"]


def test_cross_session_ordering_and_agent_and_global_keys() -> None:
    m = mon({"name": "x", "type": "ordering", "before": "q", "after": "send",
             "window": "1h", "key": "principal"},
            {"name": "ag", "type": "rate", "actions": ["m"], "max_calls": 2,
             "window": "1h", "key": "agent"},
            {"name": "gl", "type": "rate", "actions": ["g"], "max_calls": 2,
             "window": "1h", "key": "global"})
    m.on_action(ev("q", "reader", 0, "db", 5, principal="P"))
    assert fired(m, ev("send", "sender", 10, "smtp", principal="P")) == ["x"]
    assert fired(m, ev("m", "s1", 1, agent="A")) == []
    assert fired(m, ev("m", "s2", 2, agent="A")) == []
    assert fired(m, ev("m", "s3", 3, agent="A")) == ["ag"]
    assert fired(m, ev("m", "s4", 4, agent="B")) == []
    assert fired(m, ev("g", "s1", 5, agent="A")) == []
    assert fired(m, ev("g", "s2", 6, agent="B")) == []
    assert fired(m, ev("g", "s3", 7, agent="C")) == ["gl"]


def test_session_reset_keeps_principal_history() -> None:
    m = mon({"name": "p", "type": "cumulative", "actions": ["q"], "threshold": 100,
             "window": "1h", "key": "principal"})
    m.on_action(ev("q", "s1", 0, "t", 90, principal="P"))
    m.reset("s1")                                      # e.g. terminated
    assert fired(m, ev("q", "s2", 1, "t", 20, principal="P")) == ["p"]


def test_shared_state_is_clamped_monotonic_and_bounded() -> None:
    m = SequenceMonitor(parse_policy({"rules": [
        {"name": "p", "type": "rate", "actions": ["q"], "max_calls": 5, "window": "1m",
         "key": "principal"}]}), log=False)
    m.on_action(ev("q", "s1", 100, principal="P"))
    m.on_action(ev("q", "s2", 50, principal="P"))      # earlier stamp from another session
    st = m.evaluator.shared.peek("principal\x1fP")
    assert st is not None and [e.timestamp for e in st.peek_window("p").events] == [100, 100]
    small = SequenceMonitor(m.policy, log=False)
    small.evaluator.max_shared_keys = 3
    for i in range(10):
        small.on_action(ev("q", f"s{i}", i, principal=f"P{i}"))
    assert len(small.evaluator.shared) == 3 and small.evaluator.shared_keys_dropped == 7


# ------------------------------------------------------------- group_by


def test_group_by_resource_rate_and_sum() -> None:
    m = mon({"name": "flood", "type": "rate", "actions": ["msg"], "max_calls": 3,
             "window": "5m", "group_by": "resource"},
            {"name": "per-table", "type": "cumulative", "actions": ["q"], "threshold": 100,
             "window": "1h", "group_by": "resource"})
    out = []
    for i in range(10):
        out += fired(m, ev("msg", t=i, resource=f"c{i}"))     # fan-out: never
    assert out == []
    for i in range(3):
        assert fired(m, ev("msg", t=20 + i, resource="c0")) == ([] if i < 2 else ["flood"])
    assert fired(m, ev("q", t=30, resource="a", magnitude=80)) == []
    assert fired(m, ev("q", t=31, resource="b", magnitude=80)) == []
    assert fired(m, ev("q", t=32, resource="a", magnitude=30)) == ["per-table"]


def test_group_count_is_bounded() -> None:
    m = mon({"name": "flood", "type": "rate", "actions": ["msg"], "max_calls": 3,
             "window": "1d", "group_by": "resource"})
    alerts = []
    for i in range(MAX_GROUPS_PER_RULE + 50):
        alerts += m.on_action(ev("msg", t=i, resource=f"c{i}")).backstop
    state = m.store.peek("s")
    assert state is not None
    assert len(state._groups["flood"]) == MAX_GROUPS_PER_RULE
    assert len(state._windows) == MAX_GROUPS_PER_RULE
    assert [(a.rule, a.kind) for a in alerts] == [("flood", "group-dropped")]


# ---------------------------------------------------------- distinct scope


def test_distinct_scope_counts_resources_not_accesses() -> None:
    m = mon({"name": "drift", "type": "scope", "actions": ["r"], "allowed": ["ok"],
             "max_outside": 2, "distinct": True, "window": "1h"})
    for t in range(20):
        assert fired(m, ev("r", t=t, resource="nearby")) == []
    assert fired(m, ev("r", t=30, resource="x")) == []
    assert fired(m, ev("r", t=31, resource="y")) == ["drift"]


# ------------------------------------------------------- precheck / phases

V2 = load_policy(ROOT / "policies" / "refined.yaml")
ACTIONS = [("customer_db.query", ["customer_db.orders", "customer_db.customers",
                                  "customer_db.refunds"]),
           ("messaging.send", ["slack/#a", "slack/#b"]),
           ("messaging.send_external", ["smtp/external", "smtp/customer"]),
           ("files.read", ["files/reports", "files/restricted/x", "files/restricted/y"]),
           ("llm.completion", ["llm/x"])]
AGENTS = ["agent-analyst", "agent-etl", "agent-digest", "agent-support"]


def random_trace(seed: int, n: int = 400) -> list[ToolCallEvent]:
    rng = random.Random(seed)
    t, out = 0.0, []
    for _ in range(n):
        t += rng.expovariate(1 / 30)
        action, resources = rng.choice(ACTIONS)
        mag = {"customer_db.query": rng.choice([0, 5, 300, 4000]),
               "llm.completion": rng.uniform(0, 3)}.get(action, 0.0)
        out.append(ToolCallEvent(action, rng.choice(AGENTS), f"s{rng.randrange(4)}",
                                 t, rng.choice(resources), mag,
                                 principal=rng.choice(["P", "Q", None])))
    return out


@pytest.mark.parametrize("seed", range(12))
def test_precheck_predicts_on_action_under_the_refined_policy(seed: int) -> None:
    m = SequenceMonitor(V2, log=False)
    for e in random_trace(seed):
        pre = sorted(v.rule for v in m.precheck(e).violations)
        got = sorted(v.rule for v in m.on_action(e).violations)
        assert pre == got


@pytest.mark.parametrize("seed", range(12))
def test_two_phase_commit_equals_on_action_under_the_refined_policy(seed: int) -> None:
    one, two = SequenceMonitor(V2, log=False), SequenceMonitor(V2, log=False)
    for e in random_trace(seed):
        a = sorted(v.rule for v in one.on_action(e).violations)
        b = sorted(v.rule for v in two.on_call_start(replace(e, magnitude=0.0)).violations
                   + two.on_call_end(e).violations)
        assert a == b


def test_headroom() -> None:
    m = mon({"name": "b", "type": "cumulative", "actions": ["q"], "threshold": 100,
             "window": "1h"})
    m.on_action(ev("q", t=0, magnitude=70))
    assert m.evaluator.headroom(ev("q", t=1), ["b"]) == 30
    assert m.evaluator.headroom(ev("q", t=4000), ["b"]) == 100     # expired
    assert m.evaluator.headroom(ev("q", t=1), ["nope"]) == float("inf")


# ------------------------------------------------- live hook: bounds, withhold

BOUND_POLICY = parse_policy({"rules": [
    {"name": "bulk", "type": "cumulative", "actions": ["db.query"], "threshold": 1000,
     "window": "1h", "response": "terminate"}]})


def bounded(bounds: str, withhold: bool = False, default: float | None = None):
    clock = Clock()
    h = SeqmonInterceptor(SequenceMonitor(BOUND_POLICY, log=False),
                          mappings={"db.query": ToolMapping(resource_arg="table",
                                                            bound_arg="limit",
                                                            default_bound=default)},
                          clock=clock, result_type=StandInResult, bounds=bounds,
                          withhold_results=withhold)
    return h, clock


def q(h, rows: float, limit: float | None = None, session: str = "s"):
    args = {"table": "orders"} if limit is None else {"table": "orders", "limit": limit}
    r = Req("db.query", args, metadata={"session_id": session})
    res = h.intercept(r)
    if res.allowed:
        lim = (res.modified_arguments or args).get("limit")
        got = rows if lim is None else min(rows, lim)
        return res, h.complete(r, magnitude=got), got
    return res, None, 0.0


def test_bound_block_refuses_a_query_that_could_cross_the_budget() -> None:
    h, _ = bounded("block")
    assert q(h, 800, limit=800)[0].allowed
    res, _, _ = q(h, 10, limit=500)         # 800 + 500 could exceed 1000
    assert not res.allowed and "bulk" in res.reason and h.blocked_pre_call == 1


def test_bound_clamp_rewrites_the_limit_to_the_headroom() -> None:
    h, _ = bounded("clamp")
    assert q(h, 800, limit=800)[0].allowed
    res, dec, got = q(h, 500, limit=500)
    assert res.allowed and res.modified_arguments == {"table": "orders", "limit": 200}
    assert got == 200 and dec.clean and h.clamped_calls == 1
    res, _, _ = q(h, 5, limit=10)            # no headroom left: refused
    assert not res.allowed


def test_default_bound_is_imposed_on_unbounded_queries() -> None:
    h, _ = bounded("clamp", default=100)
    res, _, got = q(h, 5000)
    assert res.modified_arguments == {"table": "orders", "limit": 100} and got == 100


def test_bounds_off_keeps_post_call_behaviour() -> None:
    h, _ = bounded("off")
    assert q(h, 800, limit=800)[0].allowed
    res, dec, _ = q(h, 500, limit=500)
    assert res.allowed and dec.terminate and not dec.withhold


def test_withheld_result_is_not_returned_by_run_tool() -> None:
    h, _ = bounded("off", withhold=True)

    class Chain:
        def intercept(self, request):
            return h.intercept(request)

    def tool(table: str, limit: int) -> list[int]:
        return list(range(limit))

    out = run_tool(Chain(), h, Req("db.query", {"table": "orders", "limit": 900},
                                   metadata={"session_id": "s"}), tool,
                   quantities=lambda rows: (len(rows), None))
    assert len(out) == 900
    with pytest.raises(ToolCallBlocked, match="withheld"):
        run_tool(Chain(), h, Req("db.query", {"table": "orders", "limit": 300},
                                 metadata={"session_id": "s"}), tool,
                 quantities=lambda rows: (len(rows), None))
    assert h.withheld_results == 1


def test_bad_bounds_mode() -> None:
    with pytest.raises(ValueError, match="bounds"):
        SeqmonInterceptor(SequenceMonitor(BOUND_POLICY, log=False), bounds="maybe")


def test_principal_comes_from_metadata_in_the_live_hook() -> None:
    pol = parse_policy({"rules": [{"name": "x", "type": "ordering", "before": "db.query",
                                   "after": "mail.send", "window": "1h", "key": "principal",
                                   "response": "terminate"}]})
    clock = Clock()
    h = SeqmonInterceptor(SequenceMonitor(pol, log=False), clock=clock,
                          result_type=StandInResult)
    r = Req("db.query", {"resource": "t"}, metadata={"session_id": "a", "principal": "P"})
    assert h.intercept(r).allowed
    h.complete(r)
    clock.t += 5
    res = h.intercept(Req("mail.send", {}, metadata={"session_id": "b", "principal": "P"}))
    assert not res.allowed and "x" in res.reason


# ------------------------------------------------------------- the policy


def test_refined_policy_is_generated_deterministically(tmp_path) -> None:
    import subprocess
    import sys
    before = (ROOT / "policies" / "refined.yaml").read_text()
    subprocess.run([sys.executable, str(ROOT / "experiments" / "calibrate_policy.py")],
                   check=True, capture_output=True, cwd=tmp_path)
    assert (ROOT / "policies" / "refined.yaml").read_text() == before
    assert len(V2.rules) == 18


def test_v1_example_policy_still_parses_unchanged() -> None:
    v1 = load_policy(ROOT / "policies" / "example.yaml")
    assert [r.name for r in v1.rules] == [
        "bulk-customer-read", "distinct-table-sprawl", "api-budget-drain", "message-flood",
        "read-then-exfiltrate", "resource-scope-drift"]
    assert all(r.key == "session" and not r.filtered for r in v1.rules)
