"""Pre-call check and split commit (2026-11-10), against the naive oracle.

Properties:

- ``precheck`` changes no state at all (deep snapshot before == after),
  creates no session and does not move the LRU order;
- with every quantity declared, ``precheck(e).violations`` equals what
  ``on_action(e)`` then returns, rule for rule (incl. observed, elapsed);
- ``on_call_start(e)`` + ``on_call_end(e)`` is equivalent to ``on_action(e)``:
  same alerts, same final state (nothing is double counted);
- undeclared ``sum`` quantities are deferred, never guessed;
- decimal-valued sums agree with the exact oracle (BUG-001/002);
- under a small cap, the sum and distinct windows never miss a breach the
  oracle (no cap) sees, with non-negative values (backstop-flush fix).
"""

from __future__ import annotations

import math
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from naive_reference import NaiveReference
from test_property_incremental import ACTIONS, RESOURCES, SESSIONS, policies, traces

from seqmon import (
    IncrementalEvaluator,
    SequenceMonitor,
    StateStore,
    ToolCallEvent,
    parse_policy,
)
from seqmon.state import _DistinctWindow, _SumWindow

SETTINGS = settings(max_examples=200, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow])


def snapshot(e: IncrementalEvaluator) -> object:
    """Everything the evaluator holds, as plain comparable values."""
    out = []
    for sid, st_ in e.store._sessions.items():
        wins = []
        for name, w in sorted(st_._windows.items()):
            extra: tuple = ()
            if isinstance(w, _SumWindow):
                extra = (w.exact_total, tuple(tuple(b) for b in w._overflow), w.coalesced)
            if isinstance(w, _DistinctWindow):
                extra = (tuple(w._latest.items()),)
            wins.append((name, type(w).__name__, tuple(w.events), w.dropped, extra))
        out.append((sid, st_.total_events, st_.last_timestamp, st_.last_seen,
                    frozenset(st_.fired), tuple(sorted(st_.last_enabled.items())),
                    st_.clamped_events, tuple(wins), tuple(st_.pending_backstop)))
    return (tuple(out), e._last_sweep, e.store.expired, tuple(e._recent_stamps))


def key(v):
    return (v.rule, v.session_id, v.observed, v.events_elapsed, v.event.timestamp)


@SETTINGS
@given(policies(), traces(), st.booleans())
def test_precheck_is_pure_and_predicts_on_action(policy, events, repeat):
    e = IncrementalEvaluator(policy, repeat_alerts=repeat)
    for ev in events:
        before = snapshot(e)
        pc = e.precheck(ev)
        assert snapshot(e) == before
        assert pc.deferred == ()
        got = e.on_action(ev)
        assert sorted(map(key, pc.violations)) == sorted(map(key, got))


@SETTINGS
@given(policies(), traces(ordered=False, max_size=80))
def test_precheck_predicts_on_unordered_timestamps(policy, events):
    e = IncrementalEvaluator(policy, repeat_alerts=True)
    for ev in events:
        before = snapshot(e)
        pc = e.precheck(ev)
        assert snapshot(e) == before
        assert sorted(map(key, pc.violations)) == sorted(map(key, e.on_action(ev)))


@SETTINGS
@given(policies(), traces(), st.booleans())
def test_split_commit_equals_one_shot(policy, events, repeat):
    one = IncrementalEvaluator(policy, repeat_alerts=repeat)
    two = IncrementalEvaluator(policy, repeat_alerts=repeat)
    for ev in events:
        a = one.on_action(ev)
        b = two.on_call_start(ev) + two.on_call_end(ev)
        assert sorted(map(key, a)) == sorted(map(key, b))
    assert snapshot(one) == snapshot(two)


@SETTINGS
@given(policies(), traces())
def test_split_commit_matches_the_oracle(policy, events):
    two = IncrementalEvaluator(policy, repeat_alerts=True)
    got = []
    for i, ev in enumerate(events):
        for v in two.on_call_start(ev) + two.on_call_end(ev):
            got.append((v.rule, v.session_id, i, v.observed, v.events_elapsed))
    ref = [(a.rule, a.session_id, a.index, a.observed, a.events_elapsed)
           for a in NaiveReference(policy, repeat_alerts=True).run(events)]
    assert sorted(got) == sorted(ref)


# ---- decimal sums (BUG-001/002) ---------------------------------------------

@st.composite
def decimal_traces(draw):
    t = 0.0
    out = []
    for _ in range(draw(st.integers(0, 120))):
        t += draw(st.sampled_from([0.0, 0.5, 1.0, 5.0, 30.0, 400.0]))
        out.append(ToolCallEvent(
            action=draw(st.sampled_from(ACTIONS)), agent_id="a",
            session_id=draw(st.sampled_from(SESSIONS)), timestamp=t,
            resource=draw(st.sampled_from(RESOURCES)),
            magnitude=draw(st.integers(-300, 2000)) / 100,
            attributes={"rows": draw(st.integers(0, 999)) / 10},
        ))
    return out


@st.composite
def decimal_policies(draw):
    rules = []
    for i in range(draw(st.integers(1, 3))):
        rules.append({
            "name": f"r{i}", "type": "cumulative", "window": draw(st.sampled_from([5, 60, 600])),
            "threshold": draw(st.integers(0, 4000)) / 100,
            **({"attribute": "rows"} if draw(st.booleans()) else {}),
        })
    return parse_policy({"rules": rules})


@SETTINGS
@given(decimal_policies(), decimal_traces())
def test_decimal_sums_match_the_exact_oracle(policy, events):
    e = IncrementalEvaluator(policy, repeat_alerts=True)
    got = [(v.rule, v.session_id, i, v.observed, v.events_elapsed)
           for i, ev in enumerate(events) for v in e.on_action(ev)]
    ref = [(a.rule, a.session_id, a.index, a.observed, a.events_elapsed)
           for a in NaiveReference(policy, repeat_alerts=True).run(events)]
    assert got == ref


def test_long_decimal_stream_returns_exactly_to_zero():
    """1,000,000 charges at decimal values, evicted again: no residue."""
    p = parse_policy({"rules": [{"name": "c", "type": "cumulative", "threshold": 0,
                                 "window": "10s"}]})
    e = IncrementalEvaluator(p, repeat_alerts=True)
    for i in range(20_000):
        e.on_action(ToolCallEvent("q", "a", "s", i * 0.01, magnitude=(0.1, 0.2, 0.7)[i % 3]))
    assert e.on_action(ToolCallEvent("q", "a", "s", 1_000.0)) == []
    w = e.store.peek("s").window("c", 10)
    assert isinstance(w, _SumWindow) and w.exact_total == Decimal(0)


# ---- the backstop no longer loses sum / distinct information --------------

@st.composite
def flood(draw):
    t = 0.0
    out = []
    for _ in range(draw(st.integers(0, 300))):
        t += draw(st.sampled_from([0.0, 0.01, 0.5, 3.0, 20.0]))
        out.append(ToolCallEvent(
            action="q", agent_id="a", session_id="s", timestamp=t,
            resource=draw(st.sampled_from(["t0", "t1", "t2", "t3", "t4", "t5"])),
            magnitude=float(draw(st.sampled_from([0, 0, 0, 0, 1, 5, 100]))),
        ))
    return out


FLOOD_POLICY = parse_policy({"rules": [
    {"name": "sum", "type": "cumulative", "threshold": 150, "window": "1m"},
    {"name": "distinct", "type": "cumulative", "aggregate": "distinct", "threshold": 4,
     "window": "1m"},
]})


@SETTINGS
@given(flood(), st.sampled_from([5, 8, 20]))
def test_small_cap_never_misses_a_breach_the_oracle_sees(events, cap):
    e = IncrementalEvaluator(FLOOD_POLICY, store=StateStore(cap), repeat_alerts=True)
    ref = NaiveReference(FLOOD_POLICY, repeat_alerts=True)
    for i, ev in enumerate(events):
        mine = {(v.rule) for v in e.on_action(ev)}
        theirs = {a.rule for a in ref.observe(ev, i)}
        assert theirs <= mine           # never under-reports
        assert ("distinct" in mine) == ("distinct" in theirs)   # distinct is exact


def test_sum_over_report_is_bounded_by_one_bucket_width():
    """Coalesced values leave the sum at most span/16 after they expire."""
    p = parse_policy({"rules": [{"name": "s", "type": "cumulative", "threshold": 10**9,
                                 "window": "160s"}]})
    e = IncrementalEvaluator(p, store=StateStore(4))
    for i in range(100):      # 1 per second, cap 4: everything older coalesces
        e.on_action(ToolCallEvent("q", "a", "s", float(i), magnitude=1.0))
    w = e.store.peek("s").window("s", 160)
    assert w.total == 100          # all within 160 s: exact
    # (Stay under the 160 s idle gap, or the session would restart fresh.)
    e.on_action(ToolCallEvent("q", "a", "s", 250.0))    # true window (90, 250]: 91..99 = 9
    assert 9 <= w.total <= 9 + 10  # never under; over by at most one 10 s bucket
    e.on_action(ToolCallEvent("q", "a", "s", 258.0))    # true window (98, 258]: 99 = 1
    assert w.total == 1
    assert len(w._overflow) == 0


def test_zero_valued_events_are_not_retained_in_sum_windows():
    p = parse_policy({"rules": [{"name": "s", "type": "cumulative", "threshold": 5000,
                                 "window": "1h"}]})
    mon = SequenceMonitor(p, log=False, max_events_per_window=10)
    for i in range(10_000):
        mon.on_action(ToolCallEvent("q", "a", "s", i * 0.01, magnitude=0.0))
    assert mon.footprint("s") == 0


def test_backstop_alert_is_raised_once_per_rule_and_session():
    p = parse_policy({"rules": [{"name": "r", "type": "rate", "max_calls": 3,
                                 "window": "1h"}]})
    mon = SequenceMonitor(p, log=False, max_events_per_window=5)
    alerts = [mon.on_action(ToolCallEvent("q", "a", "s", float(i))).backstop for i in range(20)]
    flat = [a for x in alerts for a in x]
    assert [(a.rule, a.kind, a.timestamp) for a in flat] == [("r", "dropped", 5.0)]
    assert mon.on_action(ToolCallEvent("q", "a", "t", 0.0)).backstop == []


def test_coalescing_alert_kind():
    p = parse_policy({"rules": [{"name": "s", "type": "cumulative", "threshold": 10**6,
                                 "window": "1h"}]})
    mon = SequenceMonitor(p, log=False, max_events_per_window=3)
    flat = [a for i in range(10)
            for a in mon.on_action(ToolCallEvent("q", "a", "s", float(i), magnitude=1.0)).backstop]
    assert [(a.rule, a.kind) for a in flat] == [("s", "coalesced")]


# ---- precheck edge cases ---------------------------------------------------

ORDER = parse_policy({"rules": [
    {"name": "o", "type": "ordering", "before": "read", "after": "send", "window": "10m",
     "response": "terminate"},
    {"name": "bulk", "type": "cumulative", "actions": ["read"], "threshold": 100,
     "window": "1h", "response": "terminate"},
    {"name": "spend", "type": "cumulative", "actions": ["charge"], "attribute": "usd",
     "threshold": 10, "window": "1h", "response": "pause"},
]})


def E(action, t, s="s", m=0.0, **attrs):
    return ToolCallEvent(action, "a", s, float(t), magnitude=m, attributes=attrs)


def test_precheck_on_unknown_session_creates_nothing():
    e = IncrementalEvaluator(ORDER)
    pc = e.precheck(E("send", 0, "new"))
    assert pc.violations == [] and len(e.store) == 0


def test_precheck_does_not_reorder_sessions():
    e = IncrementalEvaluator(ORDER)
    for s in ("a", "b", "c"):
        e.on_action(E("read", 0, s))
    e.precheck(E("send", 1, "a"))
    assert e.store.order() == ["a", "b", "c"]


def test_ordering_harm_is_predicted_before_it_runs():
    e = IncrementalEvaluator(ORDER)
    e.on_action(E("read", 0, m=10))
    pc = e.precheck(E("send", 60))
    assert [v.rule for v in pc.violations] == ["o"] and pc.violations[0].observed == 60
    assert pc.blocking == pc.violations


def test_undeclared_result_size_is_deferred_not_guessed():
    e = IncrementalEvaluator(ORDER)
    e.on_action(E("read", 0, m=99))
    pc = e.precheck(E("read", 1, m=0.0), declared=())
    assert pc.violations == [] and pc.deferred == ("bulk",)
    # declared as magnitude: it is decided now
    pc = e.precheck(E("read", 1, m=5.0), declared=(None,))
    assert [v.rule for v in pc.violations] == ["bulk"]


def test_declared_attribute_is_decided_before_the_call():
    e = IncrementalEvaluator(ORDER)
    e.on_action(E("charge", 0, usd=9.9))
    assert e.precheck(E("charge", 1, usd=0.1), declared=("usd",)).violations == []
    pc = e.precheck(E("charge", 1, usd=0.2), declared=("usd",))
    assert [v.rule for v in pc.violations] == ["spend"]
    assert math.isclose(pc.violations[0].observed, 10.1)


def test_precheck_ignores_already_fired_rules_like_on_action():
    e = IncrementalEvaluator(ORDER)
    e.on_action(E("read", 0))
    assert e.on_action(E("send", 1))
    assert e.precheck(E("send", 2)).violations == []
    assert IncrementalEvaluator(ORDER, repeat_alerts=True).precheck(E("send", 2)).violations == []


def test_precheck_after_idle_gap_sees_a_fresh_session():
    e = IncrementalEvaluator(ORDER)
    e.on_action(E("read", 0))
    assert e.precheck(E("send", 3600)).violations == []        # idle >= 1h: fresh


def test_precheck_clamps_like_on_action_and_with_a_clock():
    now = [100.0]
    e = IncrementalEvaluator(ORDER, clock=lambda: now[0], max_clock_skew=5)
    e.on_action(E("read", 100))
    pc = e.precheck(E("send", 10_000))          # far future: bounded to 105
    assert pc.violations[0].event.timestamp == 105.0
    pc = e.precheck(E("send", 50))              # late: clamped to 100
    assert pc.violations[0].event.timestamp == 100.0


def test_on_call_end_does_not_count_the_call_twice():
    e = IncrementalEvaluator(ORDER)
    ev = E("read", 0, m=60)
    e.on_call_start(ev)
    e.on_call_end(ev)
    e.on_call_start(E("read", 1))
    assert e.on_call_end(E("read", 1, m=41))[0].observed == 101
    assert e.store.peek("s").total_events == 2


@pytest.mark.parametrize("bad", [0, -1])
def test_session_soft_cap_must_be_positive(bad):
    with pytest.raises(ValueError):
        IncrementalEvaluator(ORDER, session_soft_cap=bad)


def test_pressure_sweep_ignores_a_single_far_future_stamp():
    p = parse_policy({"rules": [{"name": "r", "type": "rate", "max_calls": 5,
                                 "window": "10s"}]})
    e = IncrementalEvaluator(p, session_soft_cap=50)
    for i in range(200):
        e.on_action(ToolCallEvent("x", "a", f"s{i}", i * 0.01))
    e.on_action(ToolCallEvent("x", "a", "evil", 1e12))     # one far-future stamp
    for i in range(200, 240):
        e.on_action(ToolCallEvent("x", "a", f"s{i}", i * 0.01))
    # all live (within 10 s of each other): nothing may have been dropped
    assert e.store.expired == 0


def test_pressure_sweep_can_be_disabled():
    p = parse_policy({"rules": [{"name": "r", "type": "rate", "max_calls": 5,
                                 "window": "1s"}]})
    e = IncrementalEvaluator(p, session_soft_cap=None)
    for i in range(3000):
        e.on_action(ToolCallEvent("x", "a", f"s{i}", float(i)))
    assert len(e.store) == 3000
