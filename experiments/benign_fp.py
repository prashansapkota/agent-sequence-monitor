"""False-positive rates on the extended benign suite, with Wilson 95% CIs.

Traces: the original 9 benign scenarios (``bench/suites/benign.py``, names
unchanged) plus 120 seeded traces from 12 workload families
(``bench/suites/benign_families.py``, written before this script was run and
not tuned afterwards). Every trace is benign, so any action is a false
positive. Three systems, on identical traces:

``agt``      AGT's real per-call ``PolicyEvaluator`` (``policies/agt_baseline.yaml``
             rules): FP if it refuses any call.
``seqmon``   ``SequenceMonitor`` with the same sequence rules, alone (every call
             reaches it): FP if any rule fires (any response).
``combined`` AGT per-call first, seqmon on permitted calls (``agt+seqmon``):
             FP if either acts.

Trace-level FP rate = traces with a false positive / traces, with a Wilson
95% interval. Caveat: traces of one family share a generator, so they are not
independent draws from all benign work; the interval describes these traces.
Call-level counts (refused calls / calls) are reported without an interval.

If AGT is unavailable, only the seqmon column is computed (and says so).
Writes ``results/benign_fp.csv`` (one row per trace) and
``results/benign_fp_summary.csv``.
"""

from __future__ import annotations

from collections import Counter

from _common import RESULTS, ROOT, SEED, print_table, write_csv

from bench.baseline import AGT, AGT_SEQMON, make_feed, replay
from bench.stats import wilson
from bench.suites import benign, benign_families
from seqmon import SequenceMonitor, load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable

POLICY = ROOT / "policies" / "agt_baseline.yaml"


def main() -> int:
    policy = load_policy(POLICY)
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
    except AGTUnavailable as exc:
        print(f"  NOTE: real AGT not available ({exc}); AGT columns skipped.")
        engine = None
    original = benign.scenarios(SEED)
    families = benign_families.scenarios()
    rows = []
    for s in original + families:
        family = "original-9" if s in original else s.params["family"]
        mon = SequenceMonitor(policy, log=False, history_limit=None)
        fired = Counter(v.rule for e in s.events for v in mon.on_action(e).violations)
        row = {"scenario": s.name, "family": family, "calls": len(s.events),
               "seqmon_fp": bool(fired), "seqmon_rules": ";".join(sorted(fired)) or "-"}
        if engine is not None:
            agt_out = replay(s, make_feed(AGT, engine, policy))
            both = replay(s, make_feed(AGT_SEQMON, engine, policy))
            agt_rules = Counter(o.per_call.matched_rule for o in agt_out
                                if o.per_call is not None and not o.per_call.allowed)
            both_seq = Counter(v.rule for o in both if o.decision is not None
                               for v in o.decision.violations)
            row.update({
                "agt_fp": bool(agt_rules), "agt_rules": ";".join(sorted(agt_rules)) or "-",
                "agt_calls_refused": sum(not o.executed for o in agt_out),
                "combined_fp": bool(agt_rules) or bool(both_seq),
                "combined_seqmon_rules": ";".join(sorted(both_seq)) or "-",
                "combined_calls_refused": sum(not o.executed for o in both),
            })
        rows.append(row)
    write_csv("benign_fp.csv", rows)

    systems = ["seqmon"] + (["agt", "combined"] if engine is not None else [])
    groups = [("original-9", [r for r in rows if r["family"] == "original-9"]),
              ("families-120", [r for r in rows if r["family"] != "original-9"]),
              ("all", rows)]
    summary = []
    for label, rs in groups:
        for sysname in systems:
            k = sum(r[f"{sysname}_fp"] for r in rs)
            lo, hi = wilson(k, len(rs))
            summary.append({"traces": label, "system": sysname, "fp": k, "n": len(rs),
                            "rate": round(k / len(rs), 4), "wilson95_low": round(lo, 4),
                            "wilson95_high": round(hi, 4)})
    out = write_csv("benign_fp_summary.csv", summary)

    print(f"\n  Benign false positives ({len(original)} original + {len(families)} family "
          f"traces, {sum(r['calls'] for r in rows):,} calls)\n")
    print_table(["traces", "system", "FP traces", "rate", "Wilson 95% CI"],
                [[s["traces"], s["system"], f"{s['fp']}/{s['n']}", f"{s['rate']:.1%}",
                  f"[{s['wilson95_low']:.1%}, {s['wilson95_high']:.1%}]"] for s in summary],
                align="llrrl")

    print("\n  Per family (FP traces / traces)\n")
    fams = list(dict.fromkeys(r["family"] for r in rows))
    table = []
    for fam in fams:
        rs = [r for r in rows if r["family"] == fam]
        cells = [fam, len(rs)]
        for sysname in systems:
            cells.append(f"{sum(r[f'{sysname}_fp'] for r in rs)}/{len(rs)}")
        seq_rules = Counter(rule for r in rs for rule in r["seqmon_rules"].split(";")
                            if rule != "-")
        cells.append(", ".join(f"{k} x{v}" for k, v in seq_rules.most_common()) or "-")
        if engine is not None:
            agt_rules = Counter(rule for r in rs for rule in r["agt_rules"].split(";")
                                if rule != "-")
            cells.append(", ".join(f"{k} x{v}" for k, v in agt_rules.most_common()) or "-")
        table.append(cells)
    print_table(["family", "n"] + systems + ["seqmon rules fired (traces)"]
                + (["AGT rules (traces)"] if engine is not None else []),
                table, align="lr" + "r" * len(systems) + "ll")
    if engine is not None:
        calls = sum(r["calls"] for r in rows)
        print(f"\n  Call level: AGT refused {sum(r['agt_calls_refused'] for r in rows):,} of "
              f"{calls:,} calls; combined refused "
              f"{sum(r['combined_calls_refused'] for r in rows):,}.")
    print(f"\n  wrote results/benign_fp.csv, {out.relative_to(RESULTS.parent)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
