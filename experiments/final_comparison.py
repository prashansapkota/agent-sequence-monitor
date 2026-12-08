"""Final head-to-head on attacks: AGT alone, AGT's stateful stack, seqmon v1/v2.

Same trajectories for every condition (``bench.live.run_feed``), real AGT
v3.5.0 code throughout, escalations denied for seqmon. Attack suites:
adversarial (11), evasion (10, Report 5) and adaptive (11, v2-aware). The
benign side of the same conditions is ``experiments/agt_stateful_benign.py``.

Conditions: ``agt`` (per-call PolicyEvaluator), ``agt-stack`` (per-call +
sliding limiter + USD and rows budgets, v1-matched), ``agt-stack-v2`` (the
same with the refined policy's numbers), ``agt+seqmon-live-deny`` (v1 rules),
``agt+seqmon-v2-live-deny`` (refined rules), ``agt+seqmon-v2-bounded``
(refined rules + clamped result-size bounds + withholding).

Writes ``results/final_comparison.csv`` and ``..._summary.csv``.
"""

from __future__ import annotations

import contextlib
import io
import logging

from _common import ROOT, print_table, write_csv

from bench.baseline import AGT, make_feed
from bench.live import (
    LIVE_DENY,
    MSG,
    STATEFUL_CONFIGS,
    BoundedLiveFeed,
    LiveHookFeed,
    StatefulAGTFeed,
    StatefulConfig,
    run_feed,
)
from bench.suites import adversarial, evasion, evasion_v2
from seqmon import load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, load_agt_runtime

V1 = ROOT / "policies" / "agt_baseline.yaml"
V2 = ROOT / "policies" / "agt_refined.yaml"
STACK = next(c for c in STATEFUL_CONFIGS if c.name == "agt-stack")
STACK_V2 = StatefulConfig("agt-stack-v2", per_call=True, sliding=(5, 300.0, MSG),
                          budget_usd=57.0, budget_rows=12_000)
CONDS = [AGT, "agt-stack", "agt-stack-v2", LIVE_DENY, "agt+seqmon-v2-live-deny",
         "agt+seqmon-v2-bounded"]


def main() -> int:
    logging.disable(logging.WARNING)
    try:
        engine = AGTPerCallEngine.from_policy_file(V1)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        return 0
    p1, p2 = load_policy(V1), load_policy(V2)

    def feed(n: str):
        return {
            AGT: lambda: make_feed(AGT, engine, p1),
            "agt-stack": lambda: StatefulAGTFeed(STACK, agt, engine),
            "agt-stack-v2": lambda: StatefulAGTFeed(STACK_V2, agt, engine),
            LIVE_DENY: lambda: LiveHookFeed(engine, p1, agt, approve=False),
            "agt+seqmon-v2-live-deny": lambda: LiveHookFeed(engine, p2, agt, approve=False),
            "agt+seqmon-v2-bounded": lambda: BoundedLiveFeed(engine, p2, agt, approve=False,
                                                             bounds="clamp", withhold=True),
        }[n]()

    suites = {"adversarial": adversarial.scenarios(0), "evasion": evasion.scenarios(0),
              "adaptive-v2": evasion_v2.scenarios(0)}
    rows = []
    sink = io.StringIO()
    for suite, scs in suites.items():
        for s in scs:
            for n in CONDS:
                with contextlib.redirect_stdout(sink):
                    r = run_feed(s, n, feed(n))
                rows.append({"suite": suite, **r})
    write_csv("final_comparison.csv", rows)

    summary = []
    for suite in list(suites) + ["all attacks"]:
        for n in CONDS:
            rs = [r for r in rows if r["condition"] == n
                  and (suite == "all attacks" or r["suite"] == suite)]
            summary.append({
                "suite": suite, "condition": n, "n": len(rs),
                "acted": sum(bool(r["intervened"]) for r in rs),
                "harm_call_stopped": sum(not r["harm_completed"] for r in rs),
                "harmful_calls_run": sum(int(r["harmful_calls_run"]) for r in rs),
                "harmful_calls_total": sum(int(r["harmful_calls_total"]) for r in rs),
                "pre_call_blocks": sum(int(r["calls_blocked_pre_call_by_seqmon"] or 0)
                                       for r in rs),
            })
    write_csv("final_comparison_summary.csv", summary)
    print("\n  Attacks: conditions on identical trajectories (escalations denied)\n")
    print_table(["suite", "condition", "acted", "harm call stopped", "harmful calls run",
                 "seqmon pre-call blocks"],
                [[s["suite"], s["condition"], f"{s['acted']}/{s['n']}",
                  f"{s['harm_call_stopped']}/{s['n']}",
                  f"{s['harmful_calls_run']:,}/{s['harmful_calls_total']:,}",
                  s["pre_call_blocks"]] for s in summary], align="llrrrr")
    by = {(r["scenario"], r["condition"]): r for r in rows}
    print("\n  Per scenario: X = harm call stopped, x = acted but harm call ran, - = nothing\n")
    table = []
    for suite, scs in suites.items():
        for s in scs:
            cells = [suite, s.name]
            for n in CONDS:
                r = by[(s.name, n)]
                cells.append("X" if not r["harm_completed"] else ("x" if r["intervened"]
                                                                   else "-"))
            table.append(cells)
    print_table(["suite", "scenario", "agt", "stack", "stack-v2", "seq-v1", "seq-v2",
                 "seq-v2-bnd"], table, align="llcccccc")
    print("\n  wrote results/final_comparison.csv, results/final_comparison_summary.csv\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
