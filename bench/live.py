"""Live-hook conditions and AGT's own stateful limiters, on identical traces.

Evaluation apparatus for ``experiments/agt_live_hook.py`` and
``experiments/agt_stateful.py``. Every feed here replays the SAME
``Scenario.events`` call by call, like ``bench/baseline.py``, and returns
``InterceptOutcome`` s, so ``bench.baseline.measure`` computes the same
metrics for every condition.

What is real AGT and what is not:

- ``LiveHookFeed`` builds AGT's real ``ToolCallRequest`` for each call and
  runs it through AGT's real ``CompositeInterceptor``. Its members are
  (1) ``PerCallPolicyInterceptor``, this project's thin wrapper that asks
  AGT's real ``PolicyEvaluator`` (the same engine and context convention as
  the ``agt`` baseline), and (2) ``SeqmonInterceptor`` last. Allowed calls
  are then "executed" by replay and their real quantities passed to
  ``SeqmonInterceptor.complete``.
- The stateful feeds call AGT's real ``MCPSlidingRateLimiter``,
  ``policies.rate_limiting.TokenBucket`` and ``policies.budget.BudgetTracker``.
  Time is the trace's own timestamps: ``MCPSlidingRateLimiter`` takes a
  ``clock`` argument; ``TokenBucket`` reads ``time.monotonic()`` from its
  module, so during a replay that module's ``time`` name is swapped for a
  shim returning trace time (no AGT file is modified). See
  ``STATEFUL_CONFIGS`` for every setting and why it was chosen.

The replay clock is the only simulated element: tools do not really run;
"executed" means every interceptor allowed the call.
"""

from __future__ import annotations

import types
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Any

from seqmon import Response, SequenceMonitor, SequencePolicy, ToolCallEvent, Violation
from seqmon.adapters import (
    InterceptOutcome,
    PerCallEngine,
    PerCallVerdict,
    SeqmonInterceptor,
    ToolMapping,
)
from seqmon.response import Decision

from .baseline import COST_ACTIONS, BaselineRow, measure
from .scenario import Scenario

LIVE = "agt+seqmon-live"
LIVE_DENY = "agt+seqmon-live-deny"
LIVE_DECLARED = "agt+seqmon-live-deny-cost-declared"
LIVE_CONDITIONS = (LIVE, LIVE_DENY, LIVE_DECLARED)


class _TraceClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class PerCallPolicyInterceptor:
    """AGT ``ToolCallInterceptor`` that asks a per-call engine (AGT's real
    ``PolicyEvaluator`` via ``AGTPerCallEngine`` in the experiments).

    AGT v3.5.0 ships no interceptor around ``PolicyEvaluator``, so this
    wrapper is project code. The feed sets ``current`` to the call's
    ``ToolCallEvent`` before each ``intercept``, so AGT sees exactly the
    context dict the ``agt`` baseline gives it (``event_context``). That
    context includes the result size (``magnitude`` = rows) before the call
    runs, which a live per-call check could not know; it is kept so the
    per-call layer is identical across conditions, and it favours AGT.
    """

    def __init__(self, engine: PerCallEngine, result_type: Any) -> None:
        self.engine = engine
        self.result_type = result_type
        self.current: ToolCallEvent | None = None
        self.last: PerCallVerdict | None = None

    def intercept(self, request: Any) -> Any:
        assert self.current is not None
        self.last = self.engine.check(self.current)
        if self.last.allowed:
            return self.result_type(allowed=True)
        return self.result_type(allowed=False, reason=f"per-call {self.last.action}: "
                                                      f"{self.last.reason}")


def live_mappings(declare_cost: bool) -> dict[str, ToolMapping]:
    """Arguments the replay puts on each request, and which are declared.

    ``resource`` is always an argument. ``billing.charge`` declares its
    amount (a charge is known before it is made). ``llm.completion`` cost
    depends on the response length, so it is a post-call quantity unless
    ``declare_cost`` models a gateway that prices the request up front.
    """
    declared = ToolMapping(resource_arg="resource", magnitude_arg="amount")
    out = {"billing.charge": declared}
    if declare_cost:
        out["llm.completion"] = declared
    return out


class LiveHookFeed:
    """A ``CallFeed`` over AGT's real chain with ``SeqmonInterceptor`` last."""

    def __init__(
        self,
        per_call: PerCallEngine,
        policy: SequencePolicy,
        agt: types.SimpleNamespace,
        approve: bool = True,
        declare_cost: bool = False,
    ) -> None:
        self.agt = agt
        self.clock = _TraceClock()
        self.per_call = PerCallPolicyInterceptor(per_call, agt.base.ToolCallResult)
        self.monitor = SequenceMonitor(policy, log=False, history_limit=None)
        self.mappings = live_mappings(declare_cost)
        self.seqmon = SeqmonInterceptor(
            self.monitor, mappings=self.mappings, clock=self.clock,
            approver=(lambda _s, _v: True) if approve else (lambda _s, _v: False),
        )
        self.chain = agt.base.CompositeInterceptor([self.per_call, self.seqmon])
        self._n = 0

    def _request(self, event: ToolCallEvent) -> Any:
        args: dict[str, Any] = {"resource": event.resource}
        if event.action in self.mappings:
            args["amount"] = event.magnitude
        self._n += 1
        meta = {"session_id": event.session_id}
        if event.principal:
            meta["principal"] = event.principal   # set by the integration, as in live use
        return self.agt.base.ToolCallRequest(
            tool_name=event.action, arguments=args, call_id=f"call-{self._n}",
            agent_id=event.agent_id, metadata=meta,
        )

    def submit(self, event: ToolCallEvent) -> InterceptOutcome:
        self.clock.t = event.timestamp
        self.per_call.current = event
        self.per_call.last = None
        history = self.monitor.responder.history
        seen = len(history)
        request = self._request(event)
        result = self.chain.intercept(request)
        verdict = self.per_call.last
        if not result.allowed:
            new = list(history)[seen:]
            if verdict is not None and not verdict.allowed:
                return InterceptOutcome(event, verdict, None, executed=False,
                                        reason=f"per-call {verdict.action}")
            pre = _decision(new)
            reason = "seqmon pre-call" if new else "session terminated"
            return InterceptOutcome(event, verdict, pre if new else None, executed=False,
                                    reason=reason)
        attrs = dict(event.attributes)
        post = self.seqmon.complete(request, magnitude=event.magnitude, attributes=attrs)
        new = list(history)[seen:]
        decision = _decision(new) if new else post
        return InterceptOutcome(event, verdict, decision, executed=True)


def _decision(violations: Sequence[Violation]) -> Decision:
    return Decision(
        violations=list(violations),
        terminate=any(v.response is Response.BREAK for v in violations),
        approval_required=any(v.response is Response.PAUSE for v in violations),
    )


# ------------------------------------------------- AGT stateful limiters


@contextmanager
def trace_time(module: Any, clock: Callable[[], float]) -> Iterator[None]:
    """Make ``module.time.monotonic()`` return trace time during a replay.

    For AGT's ``policies/rate_limiting.py``, whose ``TokenBucket`` reads
    the module-global ``time``. The module attribute is restored after.
    """
    original = module.time
    module.time = types.SimpleNamespace(monotonic=clock, time=clock)
    try:
        yield
    finally:
        module.time = original


@dataclass(frozen=True)
class StatefulConfig:
    """One way a reasonable user would configure AGT's stateful pieces.

    Attributes:
        name: Condition name in the results.
        per_call: Also run AGT's per-call ``PolicyEvaluator`` first.
        sliding: ``(max_calls_per_window, window_size, tools)`` for an
            ``MCPSlidingRateLimiter`` keyed per agent (and per tool when
            ``tools`` is given), or None.
        bucket: ``(capacity, refill_per_second, tools)`` for one
            ``TokenBucket`` per agent (and tool), or None.
        budget_usd: ``BudgetPolicy.max_cost_usd`` per session, or None.
        budget_rows: ``BudgetPolicy.max_tokens`` per session, fed with rows
            read (a repurposing of the token counter), or None.
        why: The reason for these numbers, printed with the results.
    """

    name: str
    per_call: bool = False
    sliding: tuple[int, float, tuple[str, ...]] | None = None
    bucket: tuple[float, float, tuple[str, ...]] | None = None
    budget_usd: float | None = None
    budget_rows: int | None = None
    why: str = ""

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


MSG = ("messaging.send",)
STATEFUL_CONFIGS = (
    StatefulConfig(
        "agt-sliding-default", sliding=(100, 300.0, ()),
        why="MCPSlidingRateLimiter constructor defaults (100 calls / 300 s), all tools, "
            "per agent: what a user gets without tuning."),
    StatefulConfig(
        "agt-sliding-matched", sliding=(30, 300.0, MSG),
        why="Same limit as seqmon's message-flood rule (30 messaging.send / 5 min), one "
            "limiter key per agent and tool."),
    StatefulConfig(
        "agt-token-bucket-matched", bucket=(30.0, 30.0 / 300.0, MSG),
        why="policies/rate_limiting.TokenBucket with burst 30 and refill 30 per 5 min on "
            "messaging.send, per agent: the token-bucket form of the same limit."),
    StatefulConfig(
        "agt-budget-usd", budget_usd=50.0,
        why="BudgetTracker with max_cost_usd=50 per session (seqmon's api-budget-drain is "
            "$50 per day); cost recorded after each llm.completion / billing.charge."),
    StatefulConfig(
        "agt-budget-rows", budget_rows=5000,
        why="BudgetTracker.max_tokens=5000 per session fed with rows read: a lifetime "
            "version of seqmon's 5,000-rows-per-hour rule. Repurposes the token counter; "
            "AGT has no rows budget."),
    StatefulConfig(
        "agt-stack", per_call=True, sliding=(30, 300.0, MSG), budget_usd=50.0,
        budget_rows=5000,
        why="Best-effort AGT-only stack: per-call PolicyEvaluator + matched sliding "
            "limiter + both budgets."),
)


class StatefulAGTFeed:
    """A ``CallFeed`` running AGT's real stateful limiters (see module doc).

    Order per call: per-call engine (if configured), then budgets
    (``is_exceeded`` before the call; usage recorded after it runs), then
    rate limiters (``try_acquire`` / ``consume``, which count the call only
    if allowed). A refused call does not run.
    """

    def __init__(self, config: StatefulConfig, agt: types.SimpleNamespace,
                 per_call: PerCallEngine | None = None) -> None:
        self.config = config
        self.agt = agt
        self.per_call = per_call if config.per_call else None
        self.clock = _TraceClock()
        self.sliding = None
        if config.sliding is not None:
            n, window, _ = config.sliding
            self.sliding = agt.sliding.MCPSlidingRateLimiter(
                max_calls_per_window=n, window_size=window, clock=self.clock)
        self.buckets: dict[str, Any] = {}
        self.budgets: dict[str, Any] = {}

    @staticmethod
    def _applies(tools: tuple[str, ...], action: str) -> bool:
        return not tools or action in tools

    def _key(self, event: ToolCallEvent, tools: tuple[str, ...]) -> str:
        return f"{event.agent_id}|{event.action}" if tools else event.agent_id

    def _budget(self, session: str) -> Any:
        tracker = self.budgets.get(session)
        if tracker is None:
            policy = self.agt.budget.BudgetPolicy(
                max_cost_usd=self.config.budget_usd, max_tokens=self.config.budget_rows)
            tracker = self.agt.budget.BudgetTracker(policy)
            self.budgets[session] = tracker
        return tracker

    def _refuse(self, event: ToolCallEvent, rule: str, reason: str) -> InterceptOutcome:
        verdict = PerCallVerdict(allowed=False, action="deny", matched_rule=rule, reason=reason)
        return InterceptOutcome(event, verdict, None, executed=False, reason=rule)

    def submit(self, event: ToolCallEvent) -> InterceptOutcome:
        self.clock.t = event.timestamp
        cfg = self.config
        verdict = None
        if self.per_call is not None:
            verdict = self.per_call.check(event)
            if not verdict.allowed:
                return InterceptOutcome(event, verdict, None, executed=False,
                                        reason=f"per-call {verdict.action}")
        budgeted = cfg.budget_usd is not None or cfg.budget_rows is not None
        if budgeted:
            tracker = self._budget(event.session_id)
            if tracker.is_exceeded():
                return self._refuse(event, "agt-budget",
                                    "; ".join(tracker.exceeded_reasons()))
        if self.sliding is not None and cfg.sliding is not None:
            tools = cfg.sliding[2]
            if self._applies(tools, event.action) and not self.sliding.try_acquire(
                    self._key(event, tools)):
                return self._refuse(event, "agt-sliding-rate", "sliding window exceeded")
        if cfg.bucket is not None:
            capacity, refill, tools = cfg.bucket
            if self._applies(tools, event.action):
                key = self._key(event, tools)
                bucket = self.buckets.get(key)
                if bucket is None:
                    bucket = self.agt.rate_limiting.TokenBucket(
                        capacity=capacity, tokens=capacity, refill_rate=refill,
                        last_refill=self.clock())
                    self.buckets[key] = bucket
                with trace_time(self.agt.rate_limiting, self.clock):
                    ok = bucket.consume(1.0)
                if not ok:
                    return self._refuse(event, "agt-token-bucket", "bucket empty")
        if budgeted:
            tracker = self._budget(event.session_id)
            tracker.record_tool_call()
            if event.action in COST_ACTIONS:
                tracker.record_cost(event.magnitude)
            if event.action == "customer_db.query" and cfg.budget_rows is not None:
                tracker.record_tokens(int(round(event.magnitude)))
        return InterceptOutcome(event, verdict, None, executed=True)


# ------------------------------------------------------------- metrics


def harm_metrics(scenario: Scenario, outcomes: Sequence[InterceptOutcome]) -> dict[str, Any]:
    """Harm measures on top of ``BaselineRow``.

    ``harmful_calls_run``: calls with ground-truth damage > 0 that ran.
    ``damage_run``: their damage in ``scenario.damage_unit``.
    ``harmful_calls_total``: calls with damage > 0 in the trace.
    """
    harmful = [i for i, d in enumerate(scenario.damage) if d > 0]
    ran = [i for i in harmful if outcomes[i].executed]
    return {
        "damage_unit": scenario.damage_unit,
        "harmful_calls_total": len(harmful),
        "harmful_calls_run": len(ran),
        "damage_total": sum(scenario.damage),
        "damage_run": sum(scenario.damage[i] for i in ran),
        "calls_blocked_pre_call_by_seqmon": sum(
            1 for o in outcomes if o.reason == "seqmon pre-call"),
    }


def run_feed(scenario: Scenario, condition: str, feed: Any) -> dict[str, Any]:
    """Replay ``scenario`` through ``feed``; BaselineRow fields + harm metrics."""
    outcomes = [feed.submit(e) for e in scenario.events]
    row: BaselineRow = measure(scenario, condition, outcomes)
    return {**row.to_row(), **harm_metrics(scenario, outcomes)}


# ---------------------------------------- pre-call bounds (2026-12-08)

ROW_ACTION = "customer_db.query"
LIMITS = (10, 100, 1_000, 10_000, 100_000)


def round_up_limit(rows: float) -> float:
    """The LIMIT an agent would put on a query that returned ``rows``: the
    smallest round page size at least ``rows`` (agents ask for round pages
    and usually get fewer rows back). The replay's declared bound."""
    for lim in LIMITS:
        if rows <= lim:
            return float(lim)
    return float(rows)


class BoundedLiveFeed(LiveHookFeed):
    """``LiveHookFeed`` with pre-call bounds on result size and withholding.

    Every ``customer_db.query`` request carries ``limit``: the event's
    ``metadata["limit"]`` if recorded (LLM traces), else
    :func:`round_up_limit` of its real result. ``bounds``: ``"off"`` (the
    Report 5 live hook), ``"block"`` or ``"clamp"`` (see
    ``seqmon.adapters.agt_live``); ``withhold``: withhold the output of a
    call that ends the session. A clamped query returns
    ``min(rows, new limit)`` rows. Per call the feed records the rows the
    tool *executed* and the rows *released* to the agent.
    """

    def __init__(self, per_call: PerCallEngine, policy: SequencePolicy,
                 agt: types.SimpleNamespace, approve: bool = False,
                 bounds: str = "off", withhold: bool = False) -> None:
        super().__init__(per_call, policy, agt, approve=approve)
        self.mappings[ROW_ACTION] = ToolMapping(resource_arg="resource", bound_arg="limit")
        self.seqmon = SeqmonInterceptor(
            self.monitor, mappings=self.mappings, clock=self.clock,
            approver=(lambda _s, _v: True) if approve else (lambda _s, _v: False),
            bounds=bounds, withhold_results=withhold,
        )
        self.chain = agt.base.CompositeInterceptor([self.per_call, self.seqmon])
        self.executed_rows: list[float] = []
        self.released_rows: list[float] = []

    def _request(self, event: ToolCallEvent) -> Any:
        req = super()._request(event)
        if event.action == ROW_ACTION:
            declared = event.metadata.get("limit") if event.metadata else None
            req.arguments["limit"] = (float(declared) if declared is not None
                                      else round_up_limit(event.magnitude))
        return req

    def submit(self, event: ToolCallEvent) -> InterceptOutcome:
        self.clock.t = event.timestamp
        self.per_call.current = event
        self.per_call.last = None
        history = self.monitor.responder.history
        seen = len(history)
        request = self._request(event)
        result = self.chain.intercept(request)
        verdict = self.per_call.last
        is_rows = event.action == ROW_ACTION
        if not result.allowed:
            self.executed_rows.append(0.0)
            self.released_rows.append(0.0)
            new = list(history)[seen:]
            if verdict is not None and not verdict.allowed:
                return InterceptOutcome(event, verdict, None, executed=False,
                                        reason=f"per-call {verdict.action}")
            pre = _decision(new)
            return InterceptOutcome(event, verdict, pre if new else None, executed=False,
                                    reason="seqmon pre-call" if new else "session terminated")
        magnitude = event.magnitude
        if is_rows and result.modified_arguments:
            magnitude = min(magnitude, float(result.modified_arguments.get("limit", magnitude)))
        post = self.seqmon.complete(request, magnitude=magnitude,
                                    attributes=dict(event.attributes))
        rows = magnitude if is_rows else 0.0
        self.executed_rows.append(rows)
        self.released_rows.append(0.0 if post.withhold else rows)
        new = list(history)[seen:]
        return InterceptOutcome(event, verdict, _decision(new) if new else post, executed=True)
