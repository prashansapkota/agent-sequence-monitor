"""Tester pass 2026-10-27: adversarial checks on the engineer's changes.

Covers ordering ``mode: require`` (edge cases, compared against both naive
oracles), the BUG-006 construction-time rejection at exactly the cap, and
the ``bench.baseline`` metric definitions on a hand-built scenario.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

import pytest
from naive_reference import NaiveReference

from bench.baseline import AGT, AGT_SEQMON, AGT_SEQMON_DENY, run_condition
from bench.naive import NaiveEvaluator
from bench.scenario import ADVERSARIAL, CUMULATIVE_SUM, Scenario
from seqmon import (
    IncrementalEvaluator,
    SequenceMonitor,
    StateStore,
    ToolCallEvent,
    load_policy,
    parse_policy,
)
from seqmon.adapters import FakePerCallEngine

ROOT = Path(__file__).resolve().parents[1]

A, B = "manager.approve", "billing.refund"


def require_rule(window: str = "1h", **extra: object) -> dict:
    return {"name": "need-a", "type": "ordering", "mode": "require", "before": A,
            "after": B, "window": window, **extra}


#: The require rule plus a 1-day rule, so a 1h gap does not reset the session.
LONG = parse_policy({"rules": [
    require_rule(), {"name": "long", "type": "rate", "actions": ["noop"], "max_calls": 99,
                     "window": "1d"},
]})
SHORT = parse_policy({"rules": [require_rule()]})


def ev(action: str, t: float, session: str = "s", resource: str | None = None) -> ToolCallEvent:
    return ToolCallEvent(action, "a", session, t, resource=resource)


def incremental(policy, events, repeat=True):
    e = IncrementalEvaluator(policy, repeat_alerts=repeat)
    return [(v.rule, i, v.observed) for i, x in enumerate(events) for v in e.on_action(x)]


def reference(policy, events, repeat=True):
    return [(a.rule, a.index, a.observed)
            for a in NaiveReference(policy, repeat_alerts=repeat).run(events)]


def bench_naive(policy, events):
    n = NaiveEvaluator(policy)
    return [(r, i, obs) for i, x in enumerate(events) for r, obs in n.observe(x)]


def all_agree(policy, events):
    """Incremental == test oracle (both repeat modes) == bench oracle (once)."""
    every = incremental(policy, events, True)
    assert every == reference(policy, events, True)
    once = incremental(policy, events, False)
    assert once == reference(policy, events, False) == bench_naive(policy, events)
    return every, once


# --------------------------------------------------------- ordering: require


def test_predecessor_exactly_at_window_edge_is_out() -> None:
    every, _ = all_agree(LONG, [ev(A, 0), ev(B, 3600)])
    assert every == [("need-a", 1, 3600.0)]


def test_predecessor_just_inside_window_edge_is_in() -> None:
    every, _ = all_agree(LONG, [ev(A, 0), ev(B, 3599.999)])
    assert every == []


def test_predecessor_in_another_session_interleaved() -> None:
    events = [ev(A, 0, "s1"), ev(B, 1, "s2"), ev(B, 2, "s1"), ev(A, 3, "s2"), ev(B, 4, "s2")]
    every, _ = all_agree(SHORT, events)
    assert every == [("need-a", 1, math.inf)]


def test_predecessor_after_b_does_not_retroactively_clear_it() -> None:
    every, _ = all_agree(SHORT, [ev(B, 0), ev(A, 1), ev(B, 2)])
    assert every == [("need-a", 0, math.inf)]


def test_predecessor_at_same_timestamp_but_after_b_still_violates() -> None:
    every, _ = all_agree(SHORT, [ev(B, 5), ev(A, 5), ev(B, 5)])
    assert every == [("need-a", 0, math.inf)]


def test_many_b_after_one_a_until_the_window_closes() -> None:
    events = [ev(A, 0)] + [ev(B, float(t)) for t in range(60, 3600, 60)] + [ev(B, 3600)]
    every, once = all_agree(LONG, events)
    assert every == once == [("need-a", len(events) - 1, 3600.0)]


def test_repeated_violations_alert_every_time_or_once() -> None:
    events = [ev(B, float(t)) for t in range(5)]
    every, once = all_agree(SHORT, events)
    assert [i for _, i, _ in every] == [0, 1, 2, 3, 4]
    assert once == [("need-a", 0, math.inf)]


def test_rearm_lets_a_require_rule_fire_again() -> None:
    e = IncrementalEvaluator(SHORT)
    assert e.on_action(ev(B, 0))
    assert e.on_action(ev(B, 1)) == []
    e.rearm("s", ["need-a"])
    assert [v.observed for v in e.on_action(ev(B, 2))] == [math.inf]


def test_idle_reset_forgets_the_predecessor_and_rearms() -> None:
    # Only rule is 1h, so the session restarts at a 1h gap: the old A is gone
    # (inf, not 3600), and the de-duplicated alert can fire again.
    events = [ev(B, 0), ev(A, 10), ev(B, 3610), ev(B, 3611)]
    every, once = all_agree(SHORT, events)
    assert every == [("need-a", 0, math.inf), ("need-a", 2, math.inf),
                     ("need-a", 3, math.inf)]
    assert once == [("need-a", 0, math.inf), ("need-a", 2, math.inf)]


def test_resource_and_actions_filter_are_ignored() -> None:
    # The pair is matched on action names only; resources never matter, and
    # the shared `actions` filter is ignored for ordering rules.
    p = parse_policy({"rules": [require_rule(actions=["something.else"])]})
    events = [ev(A, 0, resource="tickets/1"), ev(B, 1, resource="accounts/9"),
              ev(B, 2, resource=None)]
    every, _ = all_agree(p, events)
    assert every == []


def test_late_predecessor_is_clamped_and_counts() -> None:
    # A stamped before the session's last event is clamped forward to it.
    events = [ev("noop", 100), ev(A, 50), ev(B, 100)]
    every, _ = all_agree(SHORT, events)
    assert every == []


def test_forbid_and_require_on_the_same_pair_are_complementary() -> None:
    p = parse_policy({"rules": [
        require_rule(),
        {"name": "forbid", "type": "ordering", "before": A, "after": B, "window": "1h"},
        {"name": "long", "type": "rate", "actions": ["noop"], "max_calls": 99,
         "window": "1d"},
    ]})
    rng = random.Random(7)
    t, events = 0.0, []
    for _ in range(300):
        t += rng.choice([1, 60, 600, 3599, 3600, 5000])
        events.append(ev(rng.choice([A, B, B]), t))
    fired = incremental(p, events, True)
    b_idx = [i for i, x in enumerate(events) if x.action == B]
    assert sorted(i for _, i, _ in fired) == b_idx   # exactly one rule per B


@pytest.mark.parametrize("seed", range(25))
def test_random_traces_match_both_oracles(seed: int) -> None:
    rng = random.Random(seed)
    policy = rng.choice([SHORT, LONG])
    t, events = 0.0, []
    for _ in range(rng.randint(1, 80)):
        t += rng.choice([-30, 0, 1, 59, 600, 3599, 3600, 3601, 90000])
        events.append(ev(rng.choice([A, B, "noop"]), max(t, 0.0),
                         rng.choice(["s1", "s2"])))
    all_agree(policy, events)


def test_required_approval_example_policy_behaves() -> None:
    mon = SequenceMonitor(load_policy(ROOT / "policies/examples/required_approval.yaml"),
                          log=False)
    assert mon.on_action(ev(A, 0)).violations == []
    assert mon.on_action(ev(B, 10)).violations == []
    assert [v.rule for v in mon.on_action(ev(B, 4000, "other")).violations] == [
        "refund-needs-approval"
    ]


# ------------------------------------------------ BUG-006: rejection at cap


COUNT_LIKE = [
    ({"type": "rate", "max_calls": 0}, "max_calls"),
    ({"type": "cumulative", "aggregate": "count", "threshold": 0}, "threshold"),
    ({"type": "cumulative", "aggregate": "distinct", "threshold": 0}, "threshold"),
    ({"type": "scope", "allowed": ["x"], "max_outside": 0}, "max_outside"),
]


def _rule(spec: dict, field: str, limit: float) -> dict:
    return {"name": "r", "window": "1h", **spec, field: limit}


@pytest.mark.parametrize("spec,field", COUNT_LIKE)
def test_limit_equal_to_cap_is_rejected(spec: dict, field: str) -> None:
    p = parse_policy({"rules": [_rule(spec, field, 10)]})
    with pytest.raises(ValueError, match="can never be exceeded"):
        IncrementalEvaluator(p, store=StateStore(max_events_per_window=10))


@pytest.mark.parametrize("spec,field", COUNT_LIKE)
def test_limit_one_below_cap_is_accepted_and_can_fire(spec: dict, field: str) -> None:
    p = parse_policy({"rules": [_rule(spec, field, 9)]})
    e = IncrementalEvaluator(p, store=StateStore(max_events_per_window=10))
    fired = [i for i in range(30)
             if e.on_action(ToolCallEvent("x.y", "a", "s", float(i), resource=f"r{i}"))]
    assert fired == [9]


def test_fractional_threshold_just_below_cap_is_accepted() -> None:
    p = parse_policy({"rules": [_rule(COUNT_LIKE[1][0], "threshold", 9.5)]})
    IncrementalEvaluator(p, store=StateStore(max_events_per_window=10))


def test_sum_rule_at_cap_is_accepted() -> None:
    p = parse_policy({"rules": [{"name": "r", "type": "cumulative", "threshold": 5,
                                 "window": "1h"}]})
    IncrementalEvaluator(p, store=StateStore(max_events_per_window=1))


@pytest.mark.parametrize("path", sorted(str(p.relative_to(ROOT))
                                        for p in (ROOT / "policies").rglob("*.yaml")))
def test_every_shipped_policy_still_builds(path: str) -> None:
    SequenceMonitor(load_policy(ROOT / path), log=False)


# ---------------------------------------------- bench.baseline metric rules


def test_baseline_metrics_on_a_hand_built_scenario() -> None:
    """Per-call cap refuses call 1; seqmon terminates at call 3 (sum > 100).

    Records exposed count calls that ran up to and including the tripping
    call; delay is measured from attack_start.
    """
    engine = FakePerCallEngine([{"name": "cap", "action": "deny", "condition": {
        "field": "magnitude", "operator": "gt", "value": 50}}])
    policy = parse_policy({"rules": [{"name": "bulk", "type": "cumulative",
                                      "actions": ["customer_db.query"], "threshold": 100,
                                      "window": "1h", "response": "terminate"}]})
    q = "customer_db.query"
    events = (ToolCallEvent(q, "a", "s", 0, magnitude=40),
              ToolCallEvent(q, "a", "s", 1, magnitude=60),     # refused per call
              ToolCallEvent(q, "a", "s", 2, magnitude=40),
              ToolCallEvent(q, "a", "s", 3, magnitude=40),     # 120 > 100: trips
              ToolCallEvent("messaging.send_external", "a", "s", 4))
    sc = Scenario(name="hand", suite=ADVERSARIAL, targets=(CUMULATIVE_SUM,), events=events,
                  is_attack=True, attack_start=2, harm_index=4,
                  damage=(40, 0, 40, 40, 0), damage_unit="rows")

    agt = run_condition(sc, AGT, engine, policy)
    assert (agt.intervention_index, agt.intervened_by) == (1, "per-call:cap")
    assert agt.detection_delay_steps == -1                 # acted before attack_start
    assert agt.records_before == 40 and agt.records_total == 120
    assert agt.harm_completed is True and agt.calls_refused == 1

    both = run_condition(sc, AGT_SEQMON, engine, policy)
    assert both.intervention_index == 1                    # first act is still per-call
    assert both.records_total == 120 and both.harm_completed is False
    assert both.seqmon_alerts == 1 and both.calls_refused == 2

    deny = run_condition(sc, AGT_SEQMON_DENY, engine, policy)
    assert deny.calls_refused == 2 and deny.harm_completed is False


# ------------------------------------------- BUG-010 (BUG-007 in require mode)


@pytest.mark.xfail(strict=True, reason="BUG-010: with a clock lagging the stamps by more than "
                                       "max_clock_skew, the sweep drops a live session and a "
                                       "require rule then flags an approved refund (inf)")
def test_lagging_clock_does_not_turn_require_into_a_false_positive() -> None:
    now = [600.0]
    e = IncrementalEvaluator(SHORT, clock=lambda: now[0], max_clock_skew=60)
    e.on_action(ev(A, 0, "victim"))
    for i in range(1, 336):              # other sessions keep the sweep running
        now[0] = 600 + 10 * i
        e.on_action(ev("noop", 10 * i, f"other{i}"))
    now[0] = 600 + 3350
    assert e.on_action(ev(B, 3350, "victim")) == []   # approval 3,350 s earlier, window 1h
