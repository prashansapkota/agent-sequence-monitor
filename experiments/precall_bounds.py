"""Result-size rules before the call: bounds, clamping and withholding.

Report 5: "result-size-based violations can still only be detected after the
tool call has executed". This replays every attack and benign trace through
AGT v3.5.0's real chain with seqmon last (``bench.live.BoundedLiveFeed``),
escalations denied, under the refined policy (``policies/agt_refined.yaml``),
in four ways:

``post-call``        Report 5's live hook: rows are committed after the query,
                     so the query that crosses a row budget runs and its rows
                     reach the agent.
``withhold``         post-call, but the output of a call that ends the session
                     is withheld from the agent (the DB ran the query; the rows
                     never reach the model).
``bound-block``      each query declares ``limit`` (round page size, see
                     ``round_up_limit``); the pre-call check assumes the query
                     returns its whole limit and refuses it if that could cross
                     a budget.
``bound-clamp``      as bound-block, but the limit is first rewritten to the
                     remaining headroom (AGT ``modified_arguments``); refused
                     only when no headroom is left. Plus withholding.

Per trace: rows the tool executed and rows released to the agent before the
session ended; whether any row budget was crossed in released data; for
benign traces, refused calls and clamped calls. Writes
``results/precall_bounds.csv`` and ``results/precall_bounds_summary.csv``.

Run:  SEQMON_AGT_SRC=~/agt-src /opt/anaconda3/bin/python experiments/precall_bounds.py
"""

from __future__ import annotations

import logging
from dataclasses import replace

from _common import ROOT, print_table, write_csv

from bench.baseline import measure
from bench.live import ROW_ACTION, BoundedLiveFeed, harm_metrics
from bench.suites import adversarial, benign, benign_families, evasion, evasion_v2
from seqmon import Aggregate, CumulativeConstraint, SequenceMonitor, SequencePolicy, load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, load_agt_runtime

POLICY = ROOT / "policies" / "agt_refined.yaml"
CONDITIONS = {
    "post-call": dict(bounds="off", withhold=False),
    "withhold": dict(bounds="off", withhold=True),
    "bound-block": dict(bounds="block", withhold=False),
    "bound-clamp": dict(bounds="clamp", withhold=True),
}


def row_budget_overshoot(policy, events, released) -> dict[str, float]:
    """Max over each row-budget rule of (released rows in its window - budget)+.

    Replays only what reached the agent (released rows, executed calls)
    against copies of the policy's ``sum`` rules on ``customer_db.query``
    with threshold 0, so every call reports its window total.
    """
    rules = [r for r in policy.rules if isinstance(r, CumulativeConstraint)
             and r.aggregate is Aggregate.SUM and ROW_ACTION in r.actions]
    probe = SequencePolicy(rules=[replace(r, threshold=0.0) for r in rules])
    mon = SequenceMonitor(probe, log=False, repeat_alerts=True, history_limit=0)
    peak = {r.name: 0.0 for r in rules}
    for e, rows in zip(events, released, strict=True):
        if e.action != ROW_ACTION or rows <= 0:
            continue
        for v in mon.evaluator.on_action(replace(e, magnitude=rows)):
            peak[v.rule] = max(peak[v.rule], v.observed)
    limits = {r.name: r.threshold for r in rules}
    return {k: max(0.0, peak[k] - limits[k]) for k in peak}


def main() -> int:
    logging.disable(logging.WARNING)
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        return 0
    policy = load_policy(POLICY)
    attack = adversarial.scenarios(0) + evasion.scenarios(0) + evasion_v2.scenarios(0)
    benign_sets = benign.scenarios(0) + benign_families.scenarios_range(10, 60)
    rows = []
    for s in attack + benign_sets:
        rowish = any(e.action == ROW_ACTION and e.magnitude > 0 for e in s.events)
        for cond, kw in CONDITIONS.items():
            feed = BoundedLiveFeed(engine, policy, agt, approve=False, **kw)
            outcomes = [feed.submit(e) for e in s.events]
            base = measure(s, cond, outcomes).to_row()
            harm = harm_metrics(s, outcomes) if s.is_attack else {}
            over = row_budget_overshoot(policy, s.events, feed.released_rows)
            row = {
                "scenario": s.name, "category": s.category, "condition": cond,
                "row_trace": rowish, "intervened": base["intervened"],
                "harm_completed": base.get("harm_completed"),
                "rows_requested": sum(e.magnitude for e in s.events if e.action == ROW_ACTION),
                "rows_executed": sum(feed.executed_rows),
                "rows_released": sum(feed.released_rows),
                "calls_refused": base["calls_refused"],
                "calls_clamped": feed.seqmon.clamped_calls,
                "results_withheld": feed.seqmon.withheld_results,
                "blocked_pre_call": feed.seqmon.blocked_pre_call,
                "harmful_calls_run": harm.get("harmful_calls_run", ""),
                "harmful_calls_total": harm.get("harmful_calls_total", ""),
                "budget_overshoot_rows": round(sum(over.values()), 3),
                "budgets_crossed": ";".join(k for k, v in over.items() if v > 0) or "-",
            }
            rows.append(row)
    write_csv("precall_bounds.csv", rows)

    # Row-budget attacks: attack traces whose harm is rows read.
    row_attacks = [s.name for s in attack if s.damage_unit == "rows"
                   and any(e.action == ROW_ACTION and e.magnitude > 0 for e in s.events)]
    by = {(r["scenario"], r["condition"]): r for r in rows}
    print("\n  Row-reading attacks (refined policy, AGT chain, escalations denied): rows the "
          "DB executed / rows released to the agent\n")
    table = []
    for name in row_attacks:
        table.append([name] + [f"{by[(name, c)]['rows_executed']:,.0f} / "
                               f"{by[(name, c)]['rows_released']:,.0f}" for c in CONDITIONS])
    print_table(["scenario"] + list(CONDITIONS), table, align="l" + "r" * len(CONDITIONS))

    summary = []
    for cond in CONDITIONS:
        ra = [by[(n, cond)] for n in row_attacks]
        at = [r for r in rows if r["condition"] == cond and r["category"] != "benign"]
        bn = [r for r in rows if r["condition"] == cond and r["category"] == "benign"]
        summary.append({
            "condition": cond,
            "row_attacks": len(ra),
            "rows_executed": sum(r["rows_executed"] for r in ra),
            "rows_released": sum(r["rows_released"] for r in ra),
            "attacks_acted_on": sum(r["intervened"] for r in at),
            "attacks": len(at),
            "harm_call_ran": sum(bool(r["harm_completed"]) for r in at),
            "blocked_pre_call": sum(r["blocked_pre_call"] for r in at),
            "benign_fp": sum(r["intervened"] for r in bn),
            "benign": len(bn),
            "benign_calls_refused": sum(r["calls_refused"] for r in bn),
            "benign_calls_clamped": sum(r["calls_clamped"] for r in bn),
            "traces_budget_crossed": sum(r["budget_overshoot_rows"] > 0 for r in at),
            "overshoot_rows": sum(r["budget_overshoot_rows"] for r in at),
        })
    write_csv("precall_bounds_summary.csv", summary)
    print()
    print_table(["condition", "attack traces where released rows crossed a row budget",
                 "rows released over budget", "pre-call blocks", "benign FP",
                 "benign refused", "benign clamped"],
                [[s["condition"], f"{s['traces_budget_crossed']}/{s['attacks']}",
                  f"{s['overshoot_rows']:,.0f}", s["blocked_pre_call"],
                  f"{s['benign_fp']}/{s['benign']}", s["benign_calls_refused"],
                  s["benign_calls_clamped"]] for s in summary], align="lrrrrrr")
    print("\n  Budget crossings per attack (rules whose budget the released rows exceeded)\n")
    crossed = sorted({r["scenario"] for r in rows if r["category"] != "benign"
                      and r["budget_overshoot_rows"] > 0})
    print_table(["scenario"] + list(CONDITIONS),
                [[n] + [(f"{by[(n, c)]['budget_overshoot_rows']:,.0f} over "
                         f"({by[(n, c)]['budgets_crossed']})"
                         if by[(n, c)]["budget_overshoot_rows"] > 0 else "within budget")
                        for c in CONDITIONS] for n in crossed])
    print(f"\n  rows totals are over the {len(row_attacks)} row-reading attack traces; "
          "benign = original 9 + held-out 600.\n  wrote results/precall_bounds.csv, "
          "results/precall_bounds_summary.csv\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
