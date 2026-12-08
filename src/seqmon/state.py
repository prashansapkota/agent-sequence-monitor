"""Session state accumulator.

Holds the state the per-call engine deliberately does not: what this
session has done so far. The design constraint is that memory stays
bounded by the window and the rule set, never by session length -- an
agent running unattended for hours must not grow the monitor's footprint
without limit. That property is what makes the overhead measurement
meaningful, so it is enforced structurally rather than by convention:

- Events live in a ``deque`` per tracked key, evicted by window expiry.
- ``max_events`` caps each window as a backstop against a burst inside a
  single window, giving a hard memory ceiling. The cap comes from
  configuration: ``sequence_defaults.max_events_per_window`` in the policy
  file, or the ``max_events_per_window`` constructor argument.
- Running sums are maintained incrementally, adjusted on eviction, so
  aggregates never rescan the window. They are kept in exact decimal
  arithmetic (see :func:`exact`), so accumulation and eviction leave no
  floating-point drift (BUG-001/002).

What the cap sheds depends on the window's aggregate (2026-11-10; this
closes the ``backstop-flush`` evasion, OPEN_QUESTIONS #8):

- **Count-like windows** (``rate``, ``count``, ``scope``, ordering
  ``before`` events) shed the oldest event. The newest ``cap`` events are
  kept, so the count is ``min(cap, true count)``. ``_reject_dead_rules``
  guarantees ``limit < cap``, so the verdict cannot change.
- **Sum windows** (:class:`_SumWindow`) do not retain events whose value is
  0 (they contribute nothing), so zero-row filler costs no memory and
  cannot push anything out. When non-zero events still exceed the cap, the
  oldest is *coalesced* into a coarse time bucket instead of being
  discarded: its value stays in the running sum until the newest event in
  its bucket expires. For non-negative values the sum therefore never
  under-reports, and over-reports only by values that left the window at
  most ``span / 16`` ago (the bucket width).
- **Distinct windows** (:class:`_DistinctWindow`) keep the latest
  occurrence per resource, so repeats of one resource occupy one slot.
  The cap then only matters at ``cap`` distinct resources, at which point
  a rule with ``threshold < cap`` has already been breached.

Because eviction is by timestamp rather than wall clock, replaying a
recorded benchmark trace yields identical results every run.

Memory bounds, stated precisely:

- **Per session:** at most ``rules x max_events_per_window`` retained
  events, plus at most ``OVERFLOW_BUCKETS`` coarse buckets (three numbers
  each) per sum window, whatever the session length.
- **Across sessions:** ``StateStore`` keeps sessions in least-recently-seen
  order and :meth:`StateStore.expire_idle` drops every session idle for at
  least ``idle_ttl`` seconds before ``now``. ``IncrementalEvaluator`` keeps
  ``idle_ttl`` at least the policy's longest window, so a dropped session
  has no live event in any window *provided ``now`` is on that session's
  time base*; what is lost is then only its fired-alert record and event
  counter. If ``now`` came from another session's timestamp, a live
  session could be dropped and results would change. That is why the
  evaluator sweeps only from a clock, or from event time when the caller
  declares one shared time base (REVIEW.md R2-M1). With neither, the
  evaluator sweeps only under memory pressure (BUG-009): once more than
  ``session_soft_cap`` sessions are held it expires sessions that are idle
  against a robust watermark of recent stamps.

With a clock, idleness is judged on the clock itself: each session records
the clock reading of its last arrival (``SessionState.last_seen``), so a
session whose stamps merely lag the clock is not mistaken for an idle one
(BUG-007/010).
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Context, Decimal
from functools import lru_cache
from typing import Any, NamedTuple

from .events import ToolCallEvent
from .spec import DEFAULT_MAX_EVENTS_PER_WINDOW

# Enough digits for an exact sum of any finite doubles: the widest span
# between the largest and smallest double is about 632 decimal digits, and a
# window's retained event count adds only its own log10 on top.
_CTX = Context(prec=1000, rounding=ROUND_HALF_EVEN)
ZERO = Decimal(0)

MAX_GROUPS_PER_RULE = 1024
"""Resource groups (``group_by: resource``) one rule keeps per session.

Past it the least recently used group's window is dropped and a
``BackstopAlert`` of kind ``"group-dropped"`` is raised once per rule and
session, so memory stays bounded by ``rules x groups x max_events``."""

OVERFLOW_BUCKETS = 18
"""Upper bound on coarse overflow buckets held by one sum window.

Buckets are ``span / 16`` wide and expire with the window, so at most 16
fit inside a span, plus up to two at the edges."""


@lru_cache(maxsize=4096)
def exact(value: float) -> Decimal:
    """The decimal a float stands for: its shortest round-tripping repr.

    ``0.1`` is taken to mean exactly one tenth, which is what a policy
    author or a price list means. Binary-exact summation (``math.fsum``)
    does not achieve that: the doubles for ``0.1 * 3`` genuinely exceed the
    double for ``0.3``. Every value is exact in :data:`_CTX`, so adding and
    later subtracting it restores the running sum to the digit.

    Cached because real traces repeat a few values; the cache is bounded.
    """
    return ZERO if value == 0 else Decimal(repr(value))


class BackstopAlert(NamedTuple):
    """A window started shedding. Raised once per rule and session.

    Attributes:
        session_id: The session.
        rule: The rule whose window hit the cap.
        kind: ``"coalesced"`` (sum window: no value was lost) or
            ``"dropped"`` (count-like or distinct window: the oldest entry
            was shed; the verdict cannot change, see the module docstring).
        timestamp: The event that first caused it.
    """

    session_id: str
    rule: str
    kind: str
    timestamp: float


@dataclass
class _Window:
    """A sliding window of events: the count-like form.

    Used by rate, ``count``, scope and ordering rules, whose observation
    is the number of retained events. Sum and distinct rules use the
    subclasses below.

    Attributes:
        span: Window length in seconds.
        max_events: Hard cap on retained events (the backstop).
        attribute: Event attribute summed by :class:`_SumWindow`; ``None``
            sums ``event.magnitude``.
        events: Retained events, oldest first.
        dropped: Events shed by the ``max_events`` backstop.
        on_shed: Called with ``"dropped"``/``"coalesced"`` the first time
            this window sheds.
    """

    span: float
    max_events: int
    attribute: str | None = None
    events: deque[ToolCallEvent] = field(default_factory=deque)
    dropped: int = 0
    on_shed: Callable[[str, float], None] | None = None
    _shed_reported: bool = False

    @property
    def total(self) -> float:
        """Running sum of the window; 0 for a count-like window."""
        return 0.0

    def _note_shed(self, kind: str, ts: float) -> None:
        if not self._shed_reported:
            self._shed_reported = True
            if self.on_shed is not None:
                self.on_shed(kind, ts)

    def add(self, event: ToolCallEvent) -> None:
        """Append an event, then evict anything now outside the window."""
        self.events.append(event)
        self._evict(event.timestamp)

    def _evict(self, now: float) -> None:
        cutoff = now - self.span
        events = self.events
        while events and events[0].timestamp <= cutoff:
            events.popleft()
        if len(events) > self.max_events:
            self._note_shed("dropped", now)
            while len(events) > self.max_events:
                events.popleft()
                self.dropped += 1

    def prune(self, now: float) -> None:
        """Evict expired events without adding one.

        Needed so a constraint reading state between calls sees a window
        that is current rather than frozen at the last event.
        """
        self._evict(now)

    def count(self) -> int:
        """Number of events currently in the window. O(1)."""
        return len(self.events)

    @property
    def _resources(self) -> dict[str, int]:
        """Resource -> occurrences among retained events (inspection, O(n))."""
        out: dict[str, int] = {}
        for e in self.events:
            if e.resource is not None:
                out[e.resource] = out.get(e.resource, 0) + 1
        return out

    def distinct_resources(self) -> int:
        """Number of distinct resources in the retained events. O(n)."""
        return len(self._resources)

    def preview_count(self, now: float, adding: bool = True) -> int:
        """Read-only: :meth:`count` if an event were processed at ``now``.

        Never mutates. O(events already expired at ``now``).
        """
        cutoff = now - self.span
        expired = 0
        for e in self.events:
            if e.timestamp > cutoff:
                break
            expired += 1
        return min(len(self.events) - expired + (1 if adding else 0), self.max_events)

    def latest_live(self, now: float) -> float | None:
        """Read-only: newest retained timestamp still in the window at ``now``."""
        if self.events and self.events[-1].timestamp > now - self.span:
            return self.events[-1].timestamp
        return None


@dataclass
class _SumWindow(_Window):
    """A sliding window with an exact running sum; see the module docstring.

    Attributes:
        coalesced: Non-zero events folded into overflow buckets by the cap.
    """

    coalesced: int = 0
    _exact: Decimal = ZERO
    # [first timestamp, last timestamp, exact total] per coarse bucket.
    _overflow: deque[list[Any]] = field(default_factory=deque)

    @property
    def total(self) -> float:
        """Running sum over the window, as a float. O(1)."""
        return float(self._exact)

    @property
    def exact_total(self) -> Decimal:
        """Running sum over the window, exact. O(1)."""
        return self._exact

    def _value(self, event: ToolCallEvent) -> Decimal:
        # Inlined rather than event.value(): this is the hot path.
        attr = self.attribute
        raw = event.magnitude if attr is None else event.attributes.get(attr, 0.0)
        return ZERO if raw == 0 else exact(raw)

    def add(self, event: ToolCallEvent) -> None:
        value = self._value(event)
        if value != ZERO:
            self.events.append(event)
            self._exact = _CTX.add(self._exact, value)
        self._evict(event.timestamp)

    def _forget(self, event: ToolCallEvent) -> None:
        self._exact = _CTX.subtract(self._exact, self._value(event))

    def _coalesce(self, event: ToolCallEvent) -> None:
        """Move one event into a coarse bucket; the running sum is unchanged."""
        ts = event.timestamp
        value = self._value(event)
        buckets = self._overflow
        if buckets and ts - buckets[-1][0] < self.span / 16:
            buckets[-1][1] = ts
            buckets[-1][2] = _CTX.add(buckets[-1][2], value)
        else:
            buckets.append([ts, ts, value])
        self.coalesced += 1

    def _evict(self, now: float) -> None:
        cutoff = now - self.span
        events = self.events
        while events and events[0].timestamp <= cutoff:
            self._forget(events.popleft())
        buckets = self._overflow
        while buckets and buckets[0][1] <= cutoff:
            self._exact = _CTX.subtract(self._exact, buckets.popleft()[2])
        if len(events) > self.max_events:
            self._note_shed("coalesced", now)
            while len(events) > self.max_events:
                self._coalesce(events.popleft())

    def preview_total(self, event: ToolCallEvent) -> Decimal:
        """Read-only: the running sum if ``event`` were added now.

        Never mutates. O(events already expired at the event's timestamp).
        The cap cannot change the result: coalescing conserves the sum.
        """
        cutoff = event.timestamp - self.span
        total = self._exact
        for e in self.events:
            if e.timestamp > cutoff:
                break
            total = _CTX.subtract(total, self._value(e))
        for bucket in self._overflow:
            if bucket[1] > cutoff:
                break
            total = _CTX.subtract(total, bucket[2])
        return _CTX.add(total, self._value(event))


@dataclass
class _DistinctWindow(_Window):
    """Latest occurrence per resource; see the module docstring.

    ``_latest`` maps resource to its latest timestamp, oldest first, so
    its length is the distinct count (also readable as ``_resources``).
    """

    _latest: OrderedDict[str, float] = field(default_factory=OrderedDict)

    @property
    def _resources(self) -> OrderedDict[str, float]:  # type: ignore[override]
        return self._latest

    def add(self, event: ToolCallEvent) -> None:
        resource = event.resource
        if resource is not None:
            self._latest[resource] = event.timestamp
            self._latest.move_to_end(resource)
        self._evict(event.timestamp)

    def _evict(self, now: float) -> None:
        cutoff = now - self.span
        resources = self._latest
        while resources and next(iter(resources.values())) <= cutoff:
            resources.popitem(last=False)
        if len(resources) > self.max_events:
            self._note_shed("dropped", now)
            while len(resources) > self.max_events:
                resources.popitem(last=False)
                self.dropped += 1

    def count(self) -> int:
        """Distinct resources currently in the window. O(1)."""
        return len(self._latest)

    def distinct_resources(self) -> int:
        """Distinct resources currently in the window. O(1)."""
        return len(self._latest)

    @property
    def retained(self) -> list[str]:
        """The tracked resources, oldest first (for inspection)."""
        return list(self._latest)

    def preview_distinct(self, event: ToolCallEvent) -> int:
        """Read-only: the distinct count if ``event`` were added now.

        Never mutates. O(entries already expired at the event's timestamp).
        """
        cutoff = event.timestamp - self.span
        live = len(self._latest)
        resource = event.resource
        seen_live = False
        for ts in self._latest.values():
            if ts > cutoff:
                break
            live -= 1
        if resource is not None:
            latest = self._latest.get(resource)
            seen_live = latest is not None and latest > cutoff
            if not seen_live:
                live += 1
        return min(live, self.max_events)


class SessionState:
    """Per-session accumulator, keyed by rule name.

    Each rule gets its own window, so rules with different spans do not
    interfere and a rule can be added or removed without disturbing others.

    Session-level counters (``total_events``, ``last_timestamp``) are O(1)
    to update; per-rule windows are bounded deques.

    Args:
        session_id: Session this state belongs to.
        max_events_per_window: Hard cap on retained events per rule.
    """

    def __init__(
        self, session_id: str, max_events_per_window: int = DEFAULT_MAX_EVENTS_PER_WINDOW
    ) -> None:
        if max_events_per_window < 1:
            raise ValueError("max_events_per_window must be >= 1")
        self.session_id = session_id
        self.max_events_per_window = max_events_per_window
        self._windows: dict[str, _Window] = {}
        self.total_events = 0          # lifetime count, for latency reporting
        # None until the first event, so the first timestamp is never clamped.
        self.last_timestamp: float | None = None
        # Rules that have alerted in this session (used when repeat_alerts
        # is off). Kept here rather than in the evaluator so dropping the
        # session frees it and resetting it is O(1).
        self.fired: set[str] = set()
        # Ordering rules in ``require`` mode: timestamp of the latest enabling
        # (``before``) call per rule. One float per rule, never a deque.
        self.last_enabled: dict[str, float] = {}
        # Events whose timestamp was raised to keep the session monotonic
        # (late arrivals) or lowered to the clock bound (future stamps).
        self.clamped_events = 0
        # Clock reading of the last arrival, when the evaluator has a clock.
        # Idleness is judged on this rather than on event stamps (BUG-007).
        self.last_seen: float | None = None
        # Windows that have started shedding and not been reported yet.
        self.pending_backstop: list[BackstopAlert] = []
        # group_by rules: rule name -> group window names, least recent first.
        self._groups: dict[str, OrderedDict[str, None]] = {}
        self._groups_reported: set[str] = set()

    @staticmethod
    def group_key(rule_name: str, group: str) -> str:
        """Window name of one resource group of a ``group_by`` rule."""
        return f"{rule_name}\x1f{group}"

    def window(
        self,
        rule_name: str,
        span: float,
        attribute: str | None = None,
        kind: type[_Window] = _Window,
    ) -> _Window:
        """Get or create the window for a rule.

        ``span``, ``attribute`` and ``kind`` are only used when the window
        is created. ``kind`` is the window form the rule's aggregate needs.
        """
        win = self._windows.get(rule_name)
        if win is None:
            win = kind(
                span=span,
                max_events=self.max_events_per_window,
                attribute=attribute,
                on_shed=self._shed_reporter(rule_name),
            )
            self._windows[rule_name] = win
        return win

    def peek_window(self, rule_name: str) -> _Window | None:
        """The window for a rule if it exists; never creates one."""
        return self._windows.get(rule_name)

    def _shed_reporter(self, rule_name: str) -> Callable[[str, float], None]:
        def report(kind: str, ts: float) -> None:
            self.pending_backstop.append(BackstopAlert(self.session_id, rule_name, kind, ts))

        return report

    def record(
        self,
        rule_name: str,
        span: float,
        event: ToolCallEvent,
        attribute: str | None = None,
        kind: type[_Window] | None = None,
        group: str | None = None,
    ) -> _Window:
        """Add an event to a rule's window and return that window.

        With ``group`` the event goes to that group's own window
        (``group_by: resource``); at most :data:`MAX_GROUPS_PER_RULE`
        groups are kept per rule, least recently used dropped first.
        """
        kind = _Window if kind is None else kind
        if group is None:
            win = self.window(rule_name, span, attribute, kind)
        else:
            name = self.group_key(rule_name, group)
            groups = self._groups.setdefault(rule_name, OrderedDict())
            if name in groups:
                groups.move_to_end(name)
            else:
                groups[name] = None
                while len(groups) > MAX_GROUPS_PER_RULE:
                    old, _ = groups.popitem(last=False)
                    self._windows.pop(old, None)
                    if rule_name not in self._groups_reported:
                        self._groups_reported.add(rule_name)
                        self.pending_backstop.append(BackstopAlert(
                            self.session_id, rule_name, "group-dropped", event.timestamp))
            win = self.window(name, span, attribute, kind)
        win.add(event)
        return win

    def observe(self, event: ToolCallEvent) -> None:
        """Update session-level counters. Call once per event."""
        self.total_events += 1
        last = self.last_timestamp
        self.last_timestamp = event.timestamp if last is None else max(last, event.timestamp)

    def prune(self, now: float) -> None:
        """Evict expired events from every rule window, not only active ones."""
        for win in self._windows.values():
            win.prune(now)

    def memory_footprint(self, now: float | None = None) -> int:
        """Total events currently retained across all windows.

        The quantity the overhead experiment plots against session length;
        it should plateau rather than grow. With ``now``, windows are pruned
        to that time first, so idle rules are not counted with stale events.
        """
        if now is not None:
            self.prune(now)
        return sum(w.count() for w in self._windows.values())


class StateStore:
    """Holds ``SessionState`` for every active session.

    Sessions are kept in least-recently-seen order (``get`` moves a session
    to the end), so :meth:`expire_idle` only inspects sessions that are
    actually idle: its cost is O(sessions dropped + 1).

    Args:
        max_events_per_window: Cap passed to every ``SessionState``.
    """

    def __init__(self, max_events_per_window: int = DEFAULT_MAX_EVENTS_PER_WINDOW) -> None:
        self.max_events_per_window = max_events_per_window
        self._sessions: OrderedDict[str, SessionState] = OrderedDict()
        self.expired = 0   # sessions dropped by expire_idle, for reporting

    def get(self, session_id: str) -> SessionState:
        """Get or create the state for a session, marking it most recently seen."""
        sessions = self._sessions
        state = sessions.get(session_id)
        if state is None:
            state = SessionState(session_id, self.max_events_per_window)
            sessions[session_id] = state
        else:
            sessions.move_to_end(session_id)
        return state

    def touch(self, session_id: str) -> None:
        """Mark an existing session most recently seen."""
        self._sessions.move_to_end(session_id)

    def order(self) -> list[str]:
        """Session ids, least recently seen first (for inspection)."""
        return list(self._sessions)

    def peek(self, session_id: str) -> SessionState | None:
        """The state for a session, or ``None``; never creates one."""
        return self._sessions.get(session_id)

    def drop(self, session_id: str) -> None:
        """Forget a session, e.g. after termination."""
        self._sessions.pop(session_id, None)

    def expire_idle(self, now: float, idle_ttl: float) -> int:
        """Drop sessions last active at least ``idle_ttl`` before ``now``.

        Activity is ``last_seen`` (the clock reading of the last arrival) if
        the session has one, else its latest event timestamp. Returns the
        number of sessions dropped.
        """
        sessions = self._sessions
        cutoff = now - idle_ttl
        dropped = 0
        while sessions:
            oldest = next(iter(sessions.values()))
            last = oldest.last_seen if oldest.last_seen is not None else oldest.last_timestamp
            if last is None or last > cutoff:
                break
            sessions.popitem(last=False)
            dropped += 1
        self.expired += dropped
        return dropped

    def __len__(self) -> int:
        """Number of sessions currently held."""
        return len(self._sessions)
