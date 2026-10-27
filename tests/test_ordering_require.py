"""Ordering ``mode: require`` -- "B must be preceded by A" (OPEN_QUESTIONS #7)."""

from __future__ import annotations

import math

import pytest

from bench.naive import NaiveEvaluator
from seqmon import IncrementalEvaluator, SpecError, ToolCallEvent, parse_policy

POLICY = parse_policy({"rules": [{
    "name": "refund-needs-approval", "type": "ordering", "mode": "require",
    "before": "manager.approve", "after": "billing.refund", "window": "1h",
    "response": "break",
}]})


def ev(action: str, t: float, session: str = "s") -> ToolCallEvent:
    return ToolCallEvent(action, "a", session, t)


def run(events: list[ToolCallEvent], repeat: bool = True) -> list[tuple[int, float]]:
    e = IncrementalEvaluator(POLICY, repeat_alerts=repeat)
    return [(i, v.observed) for i, x in enumerate(events) for v in e.on_action(x)]


def test_after_without_any_before_fires_with_infinite_gap() -> None:
    assert run([ev("billing.refund", 0)]) == [(0, math.inf)]


def test_after_with_before_in_window_is_clean() -> None:
    assert run([ev("manager.approve", 0), ev("billing.refund", 3599)]) == []


def test_window_boundary_is_half_open() -> None:
    # (now - 1h, now]: a before exactly one hour earlier is out of the window.
    # A second, longer rule keeps the session from starting fresh (idle
    # expiry is the longest window), so the gap is still reported.
    policy = parse_policy({"rules": [
        *[{"name": r.name, "type": "ordering", "mode": "require", "before": "manager.approve",
           "after": "billing.refund", "window": "1h"} for r in POLICY.rules],
        {"name": "long", "type": "rate", "max_calls": 99, "window": "1d"},
    ]})
    e = IncrementalEvaluator(policy)
    e.on_action(ev("manager.approve", 0))
    assert [v.observed for v in e.on_action(ev("billing.refund", 3600))] == [3600.0]


def test_session_idle_past_the_window_starts_fresh() -> None:
    # Only rule is 1h, so a 1h gap drops the session: the old before is gone.
    assert run([ev("manager.approve", 0), ev("billing.refund", 3600)]) == [(1, math.inf)]


def test_latest_before_counts_and_state_is_one_timestamp() -> None:
    e = IncrementalEvaluator(POLICY)
    for t in range(1000):
        e.on_action(ev("manager.approve", float(t)))
    state = e.store.peek("s")
    assert state is not None
    assert state.last_enabled == {"refund-needs-approval": 999.0}
    assert state.memory_footprint() == 0      # no deque of before events
    assert e.on_action(ev("billing.refund", 4000.0)) == []


def test_before_in_another_session_does_not_count() -> None:
    assert run([ev("manager.approve", 0, "s1"), ev("billing.refund", 1, "s2")]) == [
        (1, math.inf)
    ]


def test_bench_naive_oracle_agrees() -> None:
    events = [ev("billing.refund", 0), ev("manager.approve", 10), ev("billing.refund", 20),
              ev("billing.refund", 4000), ev("manager.approve", 9000), ev("billing.refund", 9001)]
    naive = NaiveEvaluator(POLICY)
    expected = [(i, r[1]) for i, x in enumerate(events) for r in naive.observe(x)]
    assert run(events, repeat=False) == expected == [(0, math.inf), (3, math.inf)]


def test_describe_mentions_the_missing_predecessor() -> None:
    v = IncrementalEvaluator(POLICY).on_action(ev("billing.refund", 0))[0]
    assert "no enabling action yet" in v.describe()


def test_forbid_is_the_default_mode() -> None:
    p = parse_policy({"rules": [{"name": "o", "type": "ordering", "before": "a",
                                 "after": "b", "window": "1m"}]})
    assert p.rules[0].mode == "forbid"  # type: ignore[union-attr]


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(SpecError, match=r"^rules\[0\]\.mode:"):
        parse_policy({"rules": [{"name": "o", "type": "ordering", "mode": "must",
                                 "before": "a", "after": "b", "window": "1m"}]})
