"""AGT's stateful components vs seqmon on the LARGE benign suite.

Report 5 compared AGT's ``MCPSlidingRateLimiter``, ``TokenBucket`` and
``BudgetTracker`` with seqmon on the 9 original benign traces only. This
replays the same conditions (``bench.live.STATEFUL_CONFIGS`` plus the live
hook) over the 120 family traces of Report 5 (seeds 0-9), the 600 held-out
traces (seeds 10-59) and the original 9, all through real AGT v3.5.0 code,
and adds two conditions:

``agt-stack-v2``         AGT's stack configured with the refined policy's
                         numbers where AGT can express them: sliding limiter
                         5 messaging.send / 5 min per agent and tool, USD
                         budget 57, rows budget 12,000 (lifetime per session,
                         AGT has no window).
``agt+seqmon-v2-live-deny``  AGT per-call + seqmon live hook with
                         ``policies/agt_refined.yaml``, escalations denied.

A trace is a false positive when the condition refuses any call or seqmon
raises an escalation/termination. Rates carry Wilson 95% intervals. Writes
``results/agt_stateful_benign.csv`` (per trace x condition) and
``results/agt_stateful_benign_summary.csv``.

Run:  SEQMON_AGT_SRC=~/agt-src /opt/anaconda3/bin/python experiments/agt_stateful_benign.py
"""

from __future__ import annotations

import contextlib
import io
import logging

from _common import ROOT, print_table, write_csv

from bench.baseline import AGT, make_feed
from bench.live import (
    LIVE,
    LIVE_DENY,
    MSG,
    STATEFUL_CONFIGS,
    LiveHookFeed,
    StatefulAGTFeed,
    StatefulConfig,
    run_feed,
)
from bench.stats import wilson
from bench.suites import benign, benign_families
from seqmon import load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, agt_provenance, load_agt_runtime

V1 = ROOT / "policies" / "agt_baseline.yaml"
V2 = ROOT / "policies" / "agt_refined.yaml"
STACK_V2 = StatefulConfig(
    "agt-stack-v2", per_call=True, sliding=(5, 300.0, MSG), budget_usd=57.0,
    budget_rows=12_000,
    why="AGT stack with the refined policy's numbers where AGT can express them.")
LIVE_V2 = "agt+seqmon-v2-live-deny"


def main() -> int:
    logging.disable(logging.WARNING)
    try:
        engine = AGTPerCallEngine.from_policy_file(V1)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        return 0
    prov = agt_provenance(agt.root)
    p1, p2 = load_policy(V1), load_policy(V2)
    configs = list(STATEFUL_CONFIGS) + [STACK_V2]
    names = [AGT] + [c.name for c in configs] + [LIVE, LIVE_DENY, LIVE_V2]

    def feed(name: str):
        if name == AGT:
            return make_feed(AGT, engine, p1)
        if name == LIVE:
            return LiveHookFeed(engine, p1, agt, approve=True)
        if name == LIVE_DENY:
            return LiveHookFeed(engine, p1, agt, approve=False)
        if name == LIVE_V2:
            return LiveHookFeed(engine, p2, agt, approve=False)
        return StatefulAGTFeed(next(c for c in configs if c.name == name), agt, engine)

    sets = {"original-9": benign.scenarios(0),
            "families-120 (seeds 0-9)": benign_families.scenarios_range(0, 10),
            "held-out-600 (seeds 10-59)": benign_families.scenarios_range(10, 60)}
    rows = []
    sink = io.StringIO()
    for set_name, scs in sets.items():
        for s in scs:
            for n in names:
                with contextlib.redirect_stdout(sink):   # AGT's limiter prints per refusal
                    r = run_feed(s, n, feed(n))
                fp = r["calls_refused"] > 0 or r["seqmon_alerts"] > 0
                rows.append({"set": set_name, "scenario": s.name,
                             "family": s.params.get("family", "original-9"), "condition": n,
                             "calls": r["n_events"], "fp": fp,
                             "calls_refused": r["calls_refused"],
                             "seqmon_alerts": r["seqmon_alerts"],
                             "intervened_by": r["intervened_by"] or "-"})
    write_csv("agt_stateful_benign.csv", rows)

    summary = []
    for set_name in sets:
        for n in names:
            rs = [r for r in rows if r["set"] == set_name and r["condition"] == n]
            k = sum(r["fp"] for r in rs)
            lo, hi = wilson(k, len(rs))
            summary.append({"set": set_name, "condition": n, "fp": k, "n": len(rs),
                            "rate": round(k / len(rs), 4), "wilson95_low": round(lo, 4),
                            "wilson95_high": round(hi, 4),
                            "calls_refused": sum(r["calls_refused"] for r in rs),
                            "calls": sum(r["calls"] for r in rs)})
    write_csv("agt_stateful_benign_summary.csv", summary)

    print(f"\n  AGT stateful components vs seqmon on the large benign suite; AGT "
          f"{prov['describe']} ({prov['commit'][:10]})\n")
    for set_name in sets:
        print(f"  {set_name}")
        print_table(["condition", "FP traces", "rate", "Wilson 95% CI", "calls refused"],
                    [[s["condition"], f"{s['fp']}/{s['n']}", f"{s['rate']:.1%}",
                      f"[{s['wilson95_low']:.1%}, {s['wilson95_high']:.1%}]",
                      f"{s['calls_refused']:,} / {s['calls']:,}"]
                     for s in summary if s["set"] == set_name], align="lrrlr")
        print()
    print("  Families-120: which component acted (traces)\n")
    fams = list(benign_families.FAMILIES)
    short = {AGT: "pc", "agt-sliding-default": "sl-def", "agt-sliding-matched": "sl-30",
             "agt-token-bucket-matched": "tb-30", "agt-budget-usd": "bud-$",
             "agt-budget-rows": "bud-rows", "agt-stack": "stack", "agt-stack-v2": "stack-v2",
             LIVE: "seq-v1", LIVE_DENY: "seq-v1-deny", LIVE_V2: "seq-v2-deny"}
    table = []
    for fam in fams:
        cells = [fam]
        for n in names:
            rs = [r for r in rows if r["set"].startswith("families-120")
                  and r["family"] == fam and r["condition"] == n]
            cells.append(str(sum(r["fp"] for r in rs)))
        table.append(cells)
    print_table(["family"] + [short[n] for n in names], table, align="l" + "r" * len(names))
    print("\n  wrote results/agt_stateful_benign.csv, results/agt_stateful_benign_summary.csv\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
