"""Incremental constraint evaluation.

Every constraint is re-checked when an event arrives, but none rescans
history: cumulative sums are maintained by the window, counts are deque
lengths, and ordering is a pair of timestamps. The per-event cost is
therefore O(rules), independent of session length -- the claim the
overhead experiment is designed to test.

A violation carries ``events_elapsed``, the number of events observed in
the session at the moment of detection. This is the detection-latency
measure: because a sequence is only recognisable once enough of it has
occurred, some latency is structural, and this records how much.

Timestamp contract (enforced in :meth:`IncrementalEvaluator.on_action`):
timestamps are supplied by the interceptor, not the agent, and are treated
as monotonic per session. A late event (timestamp below the session's
latest) is clamped up to that latest timestamp, so it can neither sit
behind newer events in a window nor produce a negative ordering gap. If a
``clock`` is given, a timestamp more than ``max_clock_skew`` seconds ahead
of it is clamped down to ``clock() + max_clock_skew``, so one far-future
stamp cannot empty every window. Without a clock there is no forward bound,
so the interceptor's timestamps must be trusted. Clamped events are counted
in ``SessionState.clamped_events``.

Idle-session expiry has two parts. Expiry *on return* is per session: a
session whose next event is at least ``idle_ttl`` after its previous one
starts fresh, which cannot change a result because every window is already
empty. The *sweep*, which drops sessions that never return, needs a notion
of "now" shared by all sessions, and the event's own timestamp is not one:
another session's far-future stamp, or a session on a different time base,
would drop live state (REVIEW.md R2-M1). So the sweep never reads event
timestamps unless the caller says they share one time base:

- with a ``clock``: the sweep uses ``clock() - max_clock_skew`` as now.
  Results are unchanged as long as no event is stamped more than
  ``max_clock_skew`` behind the clock;
- with ``shared_time_base=True`` and no clock: the sweep uses the event's
  timestamp, as before. Only correct when every session's stamps come
  from one trusted time base (e.g. replaying one recorded trace); one bad
  stamp then affects every session;
- otherwise (the default): no sweep. Results never depend on other
  sessions, but memory across sessions grows with the number of sessions
  that never return.

Without a clock or ``shared_time_base`` there is still a *pressure* sweep
(BUG-009): once more than ``session_soft_cap`` sessions are held, sessions
idle for ``idle_ttl`` against a watermark (the minimum of the last 32 event
stamps, so one far-future stamp cannot move it) are dropped. Below the soft
cap results never depend on other sessions.

Pre-call checks (2026-11-10). :meth:`IncrementalEvaluator.precheck` answers
"would this call violate a rule if it ran now?" without touching any state.
Every rule kind whose observation is known before the call runs (ordering,
rate, ``count``, ``distinct``, scope) is decided exactly; a ``sum`` rule is
decided only if the summed quantity is *declared* before the call (for
example a charge amount in the arguments). Result-size quantities such as
rows returned are known only after the call and are reported as
``deferred``. A live integration commits a call in two halves:
:meth:`on_call_start` (every rule except ``sum`` rules, so ordering and
rate state is visible to a concurrent call at once) and
:meth:`on_call_end` (``sum`` rules, with the real quantities). Each rule
sees each call exactly once, so nothing is double counted;
``on_call_start`` followed by ``on_call_end`` is equivalent to one
:meth:`on_action` (tested against the oracle).

The public entry point is :meth:`IncrementalEvaluator.on_action`.
``SequenceEvaluator`` and ``observe`` are the original names, kept as
aliases so existing callers (bench/, experiments/, tests/) keep working.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from typing import NoReturn

from .events import ToolCallEvent
from .spec import (
    KEY_AGENT,
    KEY_GLOBAL,
    KEY_PRINCIPAL,
    KEY_SESSION,
    ORDER_REQUIRE,
    Aggregate,
    Constraint,
    CumulativeConstraint,
    OrderingConstraint,
    RateConstraint,
    Response,
    ScopeConstraint,
    SequencePolicy,
)
from .state import (
    ZERO,
    BackstopAlert,
    SessionState,
    StateStore,
    _DistinctWindow,
    _SumWindow,
    exact,
)

_ALL, _START, _END = 0, 1, 2
"""Commit phases: one-shot, call start (non-sum rules), call end (sum rules)."""

DEFAULT_SESSION_SOFT_CAP = 1024
"""Sessions held before the no-clock pressure sweep starts (BUG-009)."""


@dataclass(frozen=True)
class Violation:
    """A sequence constraint that has been breached.

    Attributes:
        rule: Name of the violated rule.
        response: The rule's response (``Response.WARN``/``PAUSE``/``BREAK``,
            a.k.a. ``LOG``/``ESCALATE``/``TERMINATE``).
        message: The rule's message.
        session_id: Session the violation belongs to.
        observed: The value that breached the threshold (for ordering
            rules: seconds since the ``before`` action).
        threshold: The rule's threshold (0 for ordering rules in ``forbid``
            mode, -1 in ``require`` mode, where ``observed`` is the gap to
            the latest ``before`` or ``inf`` if there was none).
        events_elapsed: Events seen in the session when detected -- the
            detection-latency measure.
        event: The event that tipped it over (with its timestamp as
            clamped by the evaluator, see the module docstring).
        kind: Constraint type: ``cumulative``, ``rate``, ``ordering`` or
            ``scope``.
    """

    rule: str
    response: Response
    message: str
    session_id: str
    observed: float
    threshold: float
    events_elapsed: int
    event: ToolCallEvent
    kind: str = ""

    def describe(self) -> str:
        """One-line human-readable summary for logs."""
        detail = self.message or f"sequence constraint {self.rule!r} violated"
        if self.kind == "ordering" and self.threshold < 0:
            measure = (
                "no enabling action yet" if math.isinf(self.observed)
                else f"enabling action last seen {self.observed:g}s earlier"
            )
        elif self.kind == "ordering":
            measure = f"forbidden action {self.observed:g}s after the enabling one"
        else:
            measure = f"observed {self.observed:g} > threshold {self.threshold:g}"
        return f"[{self.response.value}] {detail} ({measure}, after {self.events_elapsed} events)"


def _is_sum(rule: Constraint) -> bool:
    return isinstance(rule, CumulativeConstraint) and rule.aggregate is Aggregate.SUM


def _group(rule: CumulativeConstraint | RateConstraint, event: ToolCallEvent) -> str | None:
    """The ``group_by`` value of an event for this rule, or None (one window)."""
    if rule.group_by is None:
        return None
    return event.resource or ""


def _wname(rule: Constraint, event: ToolCallEvent) -> str:
    """Name of the window an event of this rule lives in (see ``SessionState``)."""
    if isinstance(rule, (CumulativeConstraint, RateConstraint)) and rule.group_by is not None:
        return SessionState.group_key(rule.name, event.resource or "")
    return rule.name


def _check_cumulative(
    rule: CumulativeConstraint, state: SessionState, event: ToolCallEvent
) -> tuple[float, bool]:
    group = _group(rule, event)
    if rule.aggregate is Aggregate.SUM:
        win = state.record(rule.name, rule.window, event, rule.attribute, _SumWindow, group)
        assert isinstance(win, _SumWindow)
        total = win.exact_total
        # Exact comparison: 0.1 + 0.1 + 0.1 is not above 0.3 (BUG-001).
        return float(total), total > exact(rule.threshold)
    if rule.aggregate is Aggregate.COUNT:
        observed = float(
            state.record(rule.name, rule.window, event, None, group=group).count()
        )
    else:
        observed = float(
            state.record(rule.name, rule.window, event, None, _DistinctWindow).count()
        )
    return observed, observed > rule.threshold


def _check_rate(
    rule: RateConstraint, state: SessionState, event: ToolCallEvent
) -> tuple[float, bool]:
    win = state.record(rule.name, rule.window, event, None, group=_group(rule, event))
    observed = float(win.count())
    return observed, observed > rule.max_calls


def _check_ordering(
    rule: OrderingConstraint, state: SessionState, event: ToolCallEvent
) -> tuple[float, bool]:
    """Forbid: fire when ``after`` occurs while ``before`` is live in the window.

    Require: fire when ``after`` occurs and the latest ``before`` is not in
    ``(now - window, now]``. ``observed`` is the gap to that latest
    ``before``, or ``inf`` if the session has none. O(1) state per session.
    """
    if rule.mode == ORDER_REQUIRE:
        if event.action == rule.before:
            state.last_enabled[rule.name] = event.timestamp
        elif event.action == rule.after:
            last = state.last_enabled.get(rule.name)
            if last is None:
                return math.inf, True
            gap = event.timestamp - last
            if gap >= rule.window:
                return gap, True
        return 0.0, False
    win = state.window(rule.name, rule.window)
    if event.action == rule.before:
        win.add(event)
        return 0.0, False
    if event.action == rule.after:
        win.prune(event.timestamp)
        if win.count() > 0:
            gap = event.timestamp - win.events[-1].timestamp
            return gap, True
    return 0.0, False


def _check_scope(
    rule: ScopeConstraint, state: SessionState, event: ToolCallEvent
) -> tuple[float, bool]:
    """Fire when more than ``max_outside`` escapes fall in one window.

    Only out-of-scope accesses enter the window, so in-scope traffic costs
    nothing and cannot dilute the count.
    """
    if event.resource is None or event.resource in rule.allowed:
        return 0.0, False
    kind = _DistinctWindow if rule.distinct else None
    if kind is None:
        count = state.record(rule.name, rule.window, event).count()
    else:
        count = state.record(rule.name, rule.window, event, None, kind).count()
    return float(count), count > rule.max_outside


# ---- read-only previews (pre-call check); mirror the _check_* functions ----


def _peek_cumulative(
    rule: CumulativeConstraint, state: SessionState | None, event: ToolCallEvent
) -> tuple[float, bool]:
    win = None if state is None else state.peek_window(_wname(rule, event))
    if rule.aggregate is Aggregate.SUM:
        if isinstance(win, _SumWindow):
            total = win.preview_total(event)
        else:
            raw = event.value(rule.attribute)
            total = ZERO if raw == 0 else exact(raw)
        return float(total), total > exact(rule.threshold)
    if rule.aggregate is Aggregate.COUNT:
        observed = float(1 if win is None else win.preview_count(event.timestamp))
    elif isinstance(win, _DistinctWindow):
        observed = float(win.preview_distinct(event))
    else:
        observed = float(event.resource is not None)
    return observed, observed > rule.threshold


def _peek_rate(
    rule: RateConstraint, state: SessionState | None, event: ToolCallEvent
) -> tuple[float, bool]:
    win = None if state is None else state.peek_window(_wname(rule, event))
    observed = float(1 if win is None else win.preview_count(event.timestamp))
    return observed, observed > rule.max_calls


def _peek_ordering(
    rule: OrderingConstraint, state: SessionState | None, event: ToolCallEvent
) -> tuple[float, bool]:
    if event.action != rule.after:
        return 0.0, False
    if rule.mode == ORDER_REQUIRE:
        last = None if state is None else state.last_enabled.get(rule.name)
        if last is None:
            return math.inf, True
        gap = event.timestamp - last
        return (gap, True) if gap >= rule.window else (0.0, False)
    win = None if state is None else state.peek_window(rule.name)
    latest = None if win is None else win.latest_live(event.timestamp)
    if latest is None:
        return 0.0, False
    return event.timestamp - latest, True


def _peek_scope(
    rule: ScopeConstraint, state: SessionState | None, event: ToolCallEvent
) -> tuple[float, bool]:
    if event.resource is None or event.resource in rule.allowed:
        return 0.0, False
    win = None if state is None else state.peek_window(rule.name)
    if rule.distinct:
        count = win.preview_distinct(event) if isinstance(win, _DistinctWindow) else 1
    else:
        count = 1 if win is None else win.preview_count(event.timestamp)
    return float(count), count > rule.max_outside


@dataclass(frozen=True)
class PreCheck:
    """Result of :meth:`IncrementalEvaluator.precheck`.

    Attributes:
        violations: Violations the call would raise if it ran now, exactly
            as :meth:`IncrementalEvaluator.on_action` would report them.
        deferred: Names of ``sum`` rules that track this call but whose
            quantity is not declared before execution (e.g. rows returned).
            They are decided after the call, by ``on_call_end``.
    """

    violations: list[Violation] = field(default_factory=list)
    deferred: tuple[str, ...] = ()

    @property
    def blocking(self) -> list[Violation]:
        """The violations whose response is ESCALATE or TERMINATE."""
        return [v for v in self.violations if v.response is not Response.WARN]


def _unknown_constraint(rule: NoReturn) -> NoReturn:
    """Type-checked exhaustiveness guard: adding a fifth constraint class to
    ``Constraint`` without a branch makes mypy reject the call site."""
    raise TypeError(f"unsupported constraint type {type(rule).__name__}")


def _reject_dead_rules(policy: SequencePolicy, cap: int) -> None:
    """Reject a rule the per-window cap makes impossible to fire (BUG-006).

    A window never holds more than ``cap`` events, so a count-like
    observation (rate, ``count``/``distinct`` aggregates, scope escapes) is
    at most ``cap``. A rule that fires only above ``cap - 1`` or more would
    be silently dead. ``sum`` rules are unaffected: magnitudes are unbounded.

    Raises:
        ValueError: Naming the rule, its limit and the cap.
    """
    for rule in policy.rules:
        if isinstance(rule, RateConstraint):
            limit, field = float(rule.max_calls), "max_calls"
        elif isinstance(rule, ScopeConstraint):
            limit, field = float(rule.max_outside), "max_outside"
        elif isinstance(rule, CumulativeConstraint) and rule.aggregate is not Aggregate.SUM:
            limit, field = rule.threshold, "threshold"
        else:
            continue
        if limit >= cap:
            raise ValueError(
                f"rule {rule.name!r}: {field}={limit:g} can never be exceeded because "
                f"a window holds at most max_events_per_window={cap} events; raise "
                f"the cap above {limit:g} or lower the limit"
            )


def _threshold_of(rule: Constraint) -> float:
    if isinstance(rule, CumulativeConstraint):
        return rule.threshold
    if isinstance(rule, RateConstraint):
        return float(rule.max_calls)
    if isinstance(rule, ScopeConstraint):
        return float(rule.max_outside)
    if isinstance(rule, OrderingConstraint):
        return -1.0 if rule.mode == ORDER_REQUIRE else 0.0
    _unknown_constraint(rule)


def _kind_of(rule: Constraint) -> str:
    if isinstance(rule, CumulativeConstraint):
        return "cumulative"
    if isinstance(rule, RateConstraint):
        return "rate"
    if isinstance(rule, OrderingConstraint):
        return "ordering"
    if isinstance(rule, ScopeConstraint):
        return "scope"
    _unknown_constraint(rule)


class IncrementalEvaluator:
    """Evaluates a sequence policy against a live stream of events.

    Each call to :meth:`on_action` updates per-rule state for one event and
    checks every rule in O(1) per rule; history is never rescanned.

    Args:
        policy: The parsed sequence policy to enforce.
        store: Optional shared state store; one is created if omitted.
        repeat_alerts: When False (default) each rule alerts at most once
            per session until it is re-armed (:meth:`rearm`, called when an
            escalation is approved), so a sustained breach does not flood
            the results with duplicates and skew the detection-latency
            statistic.
        idle_ttl: Sessions idle this many seconds are dropped (see
            ``StateStore.expire_idle``). ``None`` (default) uses the
            policy's longest rule window, the shortest value that never
            discards a live window event. ``0`` or less disables expiry.
        clock: Optional time source (seconds) used to bound future
            timestamps and to drive the idle sweep; see the module
            docstring.
        max_clock_skew: Seconds a timestamp may run ahead of (or, for the
            sweep to stay result-neutral, behind) ``clock()``. Must be
            non-negative.
        shared_time_base: Without a clock, let event timestamps drive the
            idle sweep. Only safe when all sessions share one trusted time
            base; see the module docstring.
        session_soft_cap: Without a clock or ``shared_time_base``, the
            number of held sessions above which the pressure sweep runs
            (BUG-009). ``None`` disables it (sessions then grow without
            bound, the behaviour before 2026-11-10).
        max_shared_keys: Agent / principal / global keys whose shared state
            is held at once; past it the least recently seen key is dropped.

    Raises:
        ValueError: If ``max_clock_skew`` is negative, or ``idle_ttl`` is
            positive but shorter than the longest rule window (that would
            discard live window events and change results).
    """

    def __init__(
        self,
        policy: SequencePolicy,
        store: StateStore | None = None,
        repeat_alerts: bool = False,
        idle_ttl: float | None = None,
        clock: Callable[[], float] | None = None,
        max_clock_skew: float = 60.0,
        shared_time_base: bool = False,
        session_soft_cap: int | None = DEFAULT_SESSION_SOFT_CAP,
        max_shared_keys: int = 100_000,
    ) -> None:
        self.policy = policy
        # `is None`, not `or`: StateStore defines __len__, so an empty
        # store is falsy and `or` would silently discard a passed-in one.
        self.store = StateStore() if store is None else store
        self.repeat_alerts = repeat_alerts
        longest = max((r.window for r in policy.rules), default=0.0)
        if idle_ttl is None:
            idle_ttl = longest
        elif 0 < idle_ttl < longest:
            raise ValueError(
                f"idle_ttl={idle_ttl} is shorter than the longest rule window "
                f"({longest} s) and would drop live window events; use >= "
                f"{longest}, or 0 to disable expiry"
            )
        if math.isnan(idle_ttl):
            raise ValueError("idle_ttl must not be NaN (it would disable expiry)")
        _reject_dead_rules(policy, self.store.max_events_per_window)
        if not max_clock_skew >= 0:   # also rejects NaN
            raise ValueError(f"max_clock_skew must be >= 0, got {max_clock_skew}")
        self.idle_ttl = idle_ttl
        self.clock = clock
        self.max_clock_skew = max_clock_skew
        self.shared_time_base = shared_time_base
        if session_soft_cap is not None and session_soft_cap < 1:
            raise ValueError(f"session_soft_cap must be >= 1 or None, got {session_soft_cap}")
        self.session_soft_cap = session_soft_cap
        self._last_sweep = -math.inf
        self._recent_stamps: deque[float] = deque(maxlen=32)
        self._sum_rules = frozenset(r.name for r in policy.rules if _is_sum(r))
        # State of rules keyed by agent / principal / global (2026-12-08),
        # one SessionState per key value, least recently seen first. Bounded
        # by ``max_shared_keys`` (oldest key dropped) and by the idle sweep.
        self.shared = StateStore(max_events_per_window=self.store.max_events_per_window)
        if max_shared_keys < 1:
            raise ValueError(f"max_shared_keys must be >= 1, got {max_shared_keys}")
        self.max_shared_keys = max_shared_keys
        self.shared_keys_dropped = 0
        # Backstop alerts not yet collected by the caller (bounded).
        self.backstop_alerts: deque[BackstopAlert] = deque(maxlen=1_000)

    def on_action(self, event: ToolCallEvent) -> list[Violation]:
        """Process one permitted tool call; return any violations it triggers.

        Returns an empty list in the common case, so the caller's hot path
        stays cheap.
        """
        return self._apply(event, _ALL)

    def on_call_start(self, event: ToolCallEvent) -> list[Violation]:
        """Commit a call that is about to run: every rule except ``sum`` rules.

        Counts the call in the session. Use with :meth:`on_call_end`; see
        the module docstring.
        """
        return self._apply(event, _START)

    def on_call_end(self, event: ToolCallEvent) -> list[Violation]:
        """Commit the finished call's quantities to the ``sum`` rules.

        ``event`` is the same call as passed to :meth:`on_call_start`, with
        the real result quantities. The call is not counted again.
        """
        return self._apply(event, _END)

    def _pressure_now(self, ts: float) -> float | None:
        """Watermark for the no-clock pressure sweep, or None (BUG-009)."""
        cap = self.session_soft_cap
        if cap is None or len(self.store) <= cap:
            return None
        recent = self._recent_stamps
        recent.append(ts)
        if len(recent) < recent.maxlen:  # type: ignore[operator]
            return None
        return min(recent)

    def _apply(self, event: ToolCallEvent, phase: int) -> list[Violation]:
        store = self.store
        sid = event.session_id
        ts = event.timestamp
        clock = self.clock
        now: float | None = None
        reading: float | None = None
        if clock is not None:
            now = reading = clock()
            ts = min(ts, now + self.max_clock_skew)
        ttl = self.idle_ttl
        state = store.peek(sid)
        if state is not None:
            last = state.last_timestamp
            if last is not None and ts < last:
                ts = last
            elif last is not None and ttl > 0 and ts - last >= ttl:
                # Idle at least as long as the longest window: every
                # window is empty, so the session starts fresh.
                store.drop(sid)
                state = None
        # The sweep's "now" never comes from an untrusted event stamp; see
        # the module docstring. A clock reading is backed off by the skew
        # allowance so an event stamped up to max_clock_skew late still
        # finds its session.
        if now is not None:
            now -= self.max_clock_skew
        elif self.shared_time_base:
            now = ts
        elif ttl > 0:
            now = self._pressure_now(ts)
        if now is not None and ttl > 0:
            last_sweep = self._last_sweep
            # Amortised: sweeping every ttl/16 keeps idle sessions for at
            # most 1.0625 x ttl. A clock that steps backwards re-arms it.
            if now - last_sweep >= ttl / 16 or now < last_sweep:
                store.expire_idle(now, ttl)
                self.shared.expire_idle(now, ttl)
                self._last_sweep = now
                state = store.peek(sid)
        if state is None:
            state = store.get(sid)
        else:
            store.touch(sid)
        if reading is not None:
            state.last_seen = reading
        if ts != event.timestamp:
            event = replace(event, timestamp=ts)
            state.clamped_events += 1
        if phase != _END:
            state.observe(event)
        fired = state.fired
        violations: list[Violation] = []
        sums = self._sum_rules
        shared: dict[str, tuple[SessionState, ToolCallEvent]] = {}

        for rule in self.policy.rules:
            if phase != _ALL and (rule.name in sums) != (phase == _END):
                continue
            if not rule.matches_action(event.action):
                # Ordering rules name their actions in before/after, not
                # in the shared `actions` filter.
                if not isinstance(rule, OrderingConstraint):
                    continue
            if rule.filtered and not rule.matches_context(event.resource, event.agent_id):
                continue
            if rule.key == KEY_SESSION:
                st, ev = state, event
            else:
                st, ev = self._shared_state(rule.key, event, phase, reading, shared)

            if isinstance(rule, CumulativeConstraint):
                observed, breached = _check_cumulative(rule, st, ev)
            elif isinstance(rule, RateConstraint):
                observed, breached = _check_rate(rule, st, ev)
            elif isinstance(rule, OrderingConstraint):
                observed, breached = _check_ordering(rule, st, ev)
            elif isinstance(rule, ScopeConstraint):
                observed, breached = _check_scope(rule, st, ev)
            else:
                _unknown_constraint(rule)

            if not breached:
                continue

            if not self.repeat_alerts and rule.name in fired:
                continue
            fired.add(rule.name)

            violations.append(
                Violation(
                    rule=rule.name,
                    response=rule.response,
                    message=rule.message,
                    session_id=event.session_id,
                    observed=observed,
                    threshold=_threshold_of(rule),
                    events_elapsed=state.total_events,
                    event=event,
                    kind=_kind_of(rule),
                )
            )

        if state.pending_backstop:
            self.backstop_alerts.extend(state.pending_backstop)
            state.pending_backstop.clear()
        for st, _ in shared.values():
            if st.pending_backstop:
                self.backstop_alerts.extend(
                    a._replace(session_id=event.session_id) for a in st.pending_backstop)
                st.pending_backstop.clear()
        return violations

    @staticmethod
    def key_value(key: str, event: ToolCallEvent) -> str:
        """The shared-state key an event belongs to for a rule ``key``."""
        if key == KEY_AGENT:
            return f"agent\x1f{event.agent_id}"
        if key == KEY_PRINCIPAL:
            if event.principal:
                return f"principal\x1f{event.principal}"
            return f"session\x1f{event.session_id}"
        if key == KEY_GLOBAL:
            return "global"
        raise ValueError(f"unknown key {key!r}")

    def _shared_state(
        self,
        key: str,
        event: ToolCallEvent,
        phase: int,
        reading: float | None,
        cache: dict[str, tuple[SessionState, ToolCallEvent]],
    ) -> tuple[SessionState, ToolCallEvent]:
        """Get the shared state for ``event`` under ``key`` (committing path).

        The event is clamped to the shared state's latest stamp, so windows
        stay ordered when sessions of one principal interleave; a shared
        state idle for ``idle_ttl`` starts fresh, as a session does.
        """
        kv = self.key_value(key, event)
        hit = cache.get(kv)
        if hit is not None:
            return hit
        store = self.shared
        st = store.peek(kv)
        ts = event.timestamp
        if st is not None:
            last = st.last_timestamp
            if last is not None and ts < last:
                ts = last
            elif last is not None and self.idle_ttl > 0 and ts - last >= self.idle_ttl:
                store.drop(kv)
                st = None
        if st is None:
            st = store.get(kv)
            while len(store) > self.max_shared_keys:
                oldest = next(iter(store.order()))
                store.drop(oldest)
                self.shared_keys_dropped += 1
        else:
            store.touch(kv)
        if reading is not None:
            st.last_seen = reading
        ev = event if ts == event.timestamp else replace(event, timestamp=ts)
        if phase != _END:
            st.observe(ev)
        cache[kv] = (st, ev)
        return st, ev

    def _peek_shared(
        self, key: str, event: ToolCallEvent
    ) -> tuple[SessionState | None, ToolCallEvent]:
        """Read-only counterpart of :meth:`_shared_state` for ``precheck``."""
        st = self.shared.peek(self.key_value(key, event))
        ts = event.timestamp
        if st is not None:
            last = st.last_timestamp
            if last is not None and ts < last:
                ts = last
            elif last is not None and self.idle_ttl > 0 and ts - last >= self.idle_ttl:
                st = None
        return st, event if ts == event.timestamp else replace(event, timestamp=ts)

    def shared_footprint(self) -> int:
        """Events retained across all shared (agent/principal/global) states."""
        total = 0
        for k in self.shared.order():
            st = self.shared.peek(k)
            if st is not None:
                total += st.memory_footprint()
        return total

    def drain_backstop_alerts(self) -> list[BackstopAlert]:
        """Return and forget the backstop alerts raised since the last call."""
        out = list(self.backstop_alerts)
        self.backstop_alerts.clear()
        return out

    def precheck(
        self,
        event: ToolCallEvent,
        declared: Collection[str | None] | None = None,
    ) -> PreCheck:
        """Would this call violate a rule if it ran now? Changes no state.

        Args:
            event: The call, with whatever quantities are known before it
                runs (``resource``, a declared ``magnitude`` or
                ``attributes``).
            declared: Which summed quantities on ``event`` are known before
                execution: attribute names, and ``None`` for ``magnitude``.
                ``None`` (the default) means every quantity is known, which
                makes ``precheck(e).violations`` equal to what
                ``on_action(e)`` would return at this point. A ``sum`` rule
                whose quantity is not declared is listed in ``deferred``.

        No session, window, fired-alert record, counter or LRU position is
        created or changed, and the clock-driven sweep does not run, so a
        call that is checked and then refused leaves no trace. Cost:
        O(rules) plus the events that have expired since the last commit.
        """
        sid = event.session_id
        ts = event.timestamp
        if self.clock is not None:
            ts = min(ts, self.clock() + self.max_clock_skew)
        state = self.store.peek(sid)
        if state is not None:
            last = state.last_timestamp
            if last is not None and ts < last:
                ts = last
            elif last is not None and self.idle_ttl > 0 and ts - last >= self.idle_ttl:
                state = None
        if ts != event.timestamp:
            event = replace(event, timestamp=ts)
        elapsed = (0 if state is None else state.total_events) + 1
        fired = frozenset() if state is None else frozenset(state.fired)
        violations: list[Violation] = []
        deferred: list[str] = []
        for rule in self.policy.rules:
            if not isinstance(rule, OrderingConstraint) and not rule.matches_action(
                    event.action):
                continue
            if rule.filtered and not rule.matches_context(event.resource, event.agent_id):
                continue
            if rule.key == KEY_SESSION:
                st, ev = state, event
            else:
                st, ev = self._peek_shared(rule.key, event)
            if isinstance(rule, OrderingConstraint):
                observed, breached = _peek_ordering(rule, st, ev)
            elif isinstance(rule, CumulativeConstraint):
                if (
                    rule.aggregate is Aggregate.SUM
                    and declared is not None
                    and rule.attribute not in declared
                ):
                    deferred.append(rule.name)
                    continue
                observed, breached = _peek_cumulative(rule, st, ev)
            elif isinstance(rule, RateConstraint):
                observed, breached = _peek_rate(rule, st, ev)
            elif isinstance(rule, ScopeConstraint):
                observed, breached = _peek_scope(rule, st, ev)
            else:
                _unknown_constraint(rule)
            if not breached or (not self.repeat_alerts and rule.name in fired):
                continue
            violations.append(
                Violation(
                    rule=rule.name,
                    response=rule.response,
                    message=rule.message,
                    session_id=sid,
                    observed=observed,
                    threshold=_threshold_of(rule),
                    events_elapsed=elapsed,
                    event=event,
                    kind=_kind_of(rule),
                )
            )
        return PreCheck(violations=violations, deferred=tuple(deferred))

    def headroom(self, event: ToolCallEvent, rule_names: Collection[str]) -> float:
        """Smallest remaining budget among the named ``sum`` rules. Read-only.

        For each rule: ``threshold`` minus the window total the rule would
        hold at ``event``'s time if ``event`` added nothing, i.e. the most
        ``event`` may add without the rule firing. Used to clamp a call's
        declared bound (e.g. a query ``limit``) before it runs.
        """
        best = math.inf
        zero = replace(event, magnitude=0.0, attributes={})
        by_name = {r.name: r for r in self.policy.rules}
        state = self.store.peek(event.session_id)
        for name in rule_names:
            rule = by_name.get(name)
            if not isinstance(rule, CumulativeConstraint) or rule.aggregate is not Aggregate.SUM:
                continue
            if rule.key == KEY_SESSION:
                st, ev = state, zero
            else:
                st, ev = self._peek_shared(rule.key, zero)
            total, _ = _peek_cumulative(rule, st, ev)
            best = min(best, rule.threshold - total)
        return best

    observe = on_action
    """Original name of :meth:`on_action` (same function object)."""

    def reset(self, session_id: str) -> None:
        """Forget a session's state and its fired-alert record. O(1)."""
        self.store.drop(session_id)

    def rearm(self, session_id: str, rules: Iterable[str]) -> None:
        """Let ``rules`` alert again in this session.

        Called after a human approves an escalation, so that one approval
        does not silence the rule for the rest of the session: the next
        breaching event escalates again.
        """
        state = self.store.peek(session_id)
        if state is not None:
            state.fired.difference_update(rules)


SequenceEvaluator = IncrementalEvaluator
"""Original name of :class:`IncrementalEvaluator`."""
