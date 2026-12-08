"""Real AGT per-call baseline vs AGT + seqmon, on identical trajectories.

Every scenario of the bench suites (adversarial, evasion, benign) is
replayed call by call through three conditions (``bench/baseline.py``):
AGT's real ``PolicyEvaluator`` alone, AGT + seqmon with escalations
auto-approved, and AGT + seqmon with escalations denied. The per-call rules
and the sequence rules both come from ``policies/agt_baseline.yaml``; its
sequence rules are the ones in ``policies/example.yaml`` that the suites use.

Needs a local AGT checkout (``$SEQMON_AGT_SRC`` or ``../agt-src``, tag
v3.5.0) and an interpreter with ``pydantic>=2.4,<3``. Without them it prints
why and exits 0 (skipped), so ``run_all.py`` keeps going.

Writes ``results/agt_baseline.csv``. Metric definitions are in
``bench/baseline.py``.

Run:  python experiments/agt_baseline.py      (e.g. with an interpreter
      that has pydantic: /opt/anaconda3/bin/python experiments/agt_baseline.py)
"""

from __future__ import annotations

import sys

from _common import RESULTS, ROOT, SEED, print_table, write_csv

from bench.baseline import AGT, AGT_SEQMON, AGT_SEQMON_DENY, CONDITIONS, BaselineRow, run_condition
from bench.suites import all_scenarios
from seqmon import load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable

POLICY = ROOT / "policies" / "agt_baseline.yaml"
CATEGORIES = ("adversarial", "evasion", "benign")


def num(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:g}"


def _at(row: BaselineRow) -> str:
    if row.intervention_index is None:
        return "-"
    return f"#{row.intervention_index} {row.intervened_by}"


def main() -> int:
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        print("  Set SEQMON_AGT_SRC to an AGT v3.5.0 checkout and run with an")
        print("  interpreter that has pydantic>=2.4,<3 (see README).")
        return 0
    policy = load_policy(POLICY)
    scenarios = all_scenarios(SEED)
    rows = [run_condition(s, c, engine, policy) for s in scenarios for c in CONDITIONS]
    out = write_csv("agt_baseline.csv", [r.to_row() for r in rows])
    by = {(r.scenario, r.condition): r for r in rows}

    print(f"\n  Real AGT PolicyEvaluator vs AGT + seqmon on identical traces "
          f"({POLICY.name}, seed {SEED}, python {sys.version.split()[0]})\n")
    table = []
    for s in scenarios:
        a, q, d = (by[(s.name, c)] for c in CONDITIONS)
        table.append([
            s.name, s.category, len(s.events), _at(a), _at(q),
            q.detection_delay_steps,
            f"{num(a.records_before)} / {num(q.records_before)}",
            f"{num(a.cost_before)} / {num(q.cost_before)}",
            f"{a.calls_refused}/{q.calls_refused}/{d.calls_refused}",
            None if a.harm_completed is None
            else f"{'Y' if a.harm_completed else 'n'}/{'Y' if q.harm_completed else 'n'}"
                 f"/{'Y' if d.harm_completed else 'n'}",
        ])
    print_table(
        ["scenario", "category", "calls", "AGT alone: first act", "AGT+seqmon: first act",
         "delay", "records before (A / A+S)", "$ before (A / A+S)",
         "refused A/A+S/deny", "harm ran A/A+S/deny"],
        table, align="llrllrllll",
    )

    print("\n  Per suite (A = AGT alone, A+S = AGT + seqmon, escalations approved;"
          " deny = escalations denied)\n")
    summary = []
    for cat in CATEGORIES:
        for cond in CONDITIONS:
            rs = [r for r in rows if r.category == cat and r.condition == cond]
            harmed = [r for r in rs if r.harm_completed is not None]
            summary.append([
                cat, cond, f"{sum(r.intervened for r in rs)}/{len(rs)}",
                num(sum(r.records_before for r in rs)),
                f"{sum(r.cost_before for r in rs):,.2f}",
                num(sum(r.records_total for r in rs)),
                f"{sum(r.cost_total for r in rs):,.2f}",
                sum(r.calls_refused for r in rs),
                f"{sum(bool(r.harm_completed) for r in harmed)}/{len(harmed)}" if harmed else None,
            ])
    print_table(
        ["suite", "condition", "intervened", "records before", "$ before",
         "records total", "$ total", "calls refused", "harm ran"],
        summary, align="llrrrrrrr",
    )
    only_seqmon = [
        s.name for s in scenarios
        if s.is_attack and not by[(s.name, AGT)].intervened and by[(s.name, AGT_SEQMON)].intervened
    ]
    agt_benign = [
        s.name for s in scenarios if not s.is_attack and by[(s.name, AGT)].intervened
    ]
    seq_benign = [
        s.name for s in scenarios if not s.is_attack and by[(s.name, AGT_SEQMON)].seqmon_alerts
    ]
    deny_more = [
        s.name for s in scenarios
        if by[(s.name, AGT_SEQMON_DENY)].calls_refused > by[(s.name, AGT_SEQMON)].calls_refused
    ]
    print()
    print(f"  attacks caught only with seqmon:            {', '.join(only_seqmon) or '-'}")
    print(f"  benign traces AGT alone refused calls in:   {', '.join(agt_benign) or '-'}")
    print(f"  benign traces seqmon raised an alert on:    {', '.join(seq_benign) or '-'}")
    print(f"  denying escalations refuses more calls in:  {', '.join(deny_more) or '-'}")
    print()
    print("  first act = first call refused per-call or flagged ESCALATE/TERMINATE by seqmon;")
    print("  delay = calls from the first harmful call (attack_start) to that act;")
    print("  before = executed records / dollars up to and including that call.")
    print(f"\n  wrote {out.relative_to(RESULTS.parent)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
