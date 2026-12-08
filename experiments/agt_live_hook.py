"""Live AGT hook vs post-call seqmon, on identical trajectories.

Every scenario of the bench suites is replayed through:

``agt``                      AGT's real PolicyEvaluator alone (as agt_baseline.py)
``agt+seqmon``               post-call seqmon (FakeAGTInterceptor feed), escalations approved
``agt+seqmon-deny``          the same, escalations denied
``agt+seqmon-live``          AGT's real CompositeInterceptor with SeqmonInterceptor last,
                             pre-call check on, escalations approved
``agt+seqmon-live-deny``     the same, escalations denied
``agt+seqmon-live-deny-cost-declared``  live, denied, and llm.completion cost declared
                             in the arguments (models a gateway that prices calls up
                             front; an assumption, reported separately)

Question answered: how many harmful calls (ground-truth damage > 0) no longer
run when seqmon can refuse a call before it executes. Result-size rules (rows
read) stay post-call in every live condition.

Needs AGT (``$SEQMON_AGT_SRC`` or ``../agt-src``) and pydantic; otherwise
prints SKIPPED and exits 0. Writes ``results/agt_live_hook.csv`` and
``results/agt_provenance.json``.

Run:  /path/to/python-with-pydantic experiments/agt_live_hook.py
"""

from __future__ import annotations

import sys

from _common import RESULTS, ROOT, SEED, print_table, write_csv, write_json

from bench.baseline import AGT, AGT_SEQMON, AGT_SEQMON_DENY, make_feed
from bench.live import LIVE, LIVE_DECLARED, LIVE_DENY, LiveHookFeed, run_feed
from bench.suites import all_scenarios
from seqmon import load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, agt_provenance, load_agt_runtime

POLICY = ROOT / "policies" / "agt_baseline.yaml"
CONDITIONS = (AGT, AGT_SEQMON, AGT_SEQMON_DENY, LIVE, LIVE_DENY, LIVE_DECLARED)
CATEGORIES = ("adversarial", "evasion", "benign")


def main() -> int:
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        return 0
    prov = agt_provenance(agt.root)
    write_json("agt_provenance.json", prov)
    policy = load_policy(POLICY)
    scenarios = all_scenarios(SEED)

    def feed(cond: str):
        if cond == LIVE:
            return LiveHookFeed(engine, policy, agt, approve=True)
        if cond == LIVE_DENY:
            return LiveHookFeed(engine, policy, agt, approve=False)
        if cond == LIVE_DECLARED:
            return LiveHookFeed(engine, policy, agt, approve=False, declare_cost=True)
        return make_feed(cond, engine, policy)

    rows = [run_feed(s, c, feed(c)) for s in scenarios for c in CONDITIONS]
    out = write_csv("agt_live_hook.csv", rows)
    by = {(r["scenario"], r["condition"]): r for r in rows}

    print(f"\n  Live AGT hook vs post-call seqmon ({POLICY.name}, seed {SEED}, "
          f"python {sys.version.split()[0]})")
    print(f"  AGT: {prov['path']} @ {prov['describe']} ({prov['commit'][:10]}), "
          f"agent_os {prov.get('agent_os_version', '?')}\n")
    table = []
    for s in scenarios:
        if not s.is_attack:
            continue
        cells = [s.name, s.category, by[(s.name, AGT)]["harmful_calls_total"]]
        for c in (AGT, AGT_SEQMON, LIVE, AGT_SEQMON_DENY, LIVE_DENY, LIVE_DECLARED):
            r = by[(s.name, c)]
            cells.append(f"{r['harmful_calls_run']} {'H' if r['harm_completed'] else '.'}")
        cells.append(by[(s.name, LIVE)]["calls_blocked_pre_call_by_seqmon"])
        table.append(cells)
    print_table(
        ["scenario", "category", "harmful", "agt", "post", "live", "post-deny", "live-deny",
         "live-deny-cost-decl", "pre-call blocks (live)"],
        table, align="llrllllllr",
    )
    print("\n  cell = harmful calls that ran, H = the harm call (harm_index) ran\n")

    summary = []
    for cat in CATEGORIES:
        for c in CONDITIONS:
            rs = [r for r in rows if r["category"] == cat and r["condition"] == c]
            attacks = [r for r in rs if r["harm_completed"] is not None]
            summary.append([
                cat, c, f"{sum(r['intervened'] for r in rs)}/{len(rs)}",
                f"{sum(r['harmful_calls_run'] for r in rs)}/"
                f"{sum(r['harmful_calls_total'] for r in rs)}",
                f"{sum(bool(r['harm_completed']) for r in attacks)}/{len(attacks)}"
                if attacks else "-",
                sum(r["calls_refused"] for r in rs),
                sum(r["calls_blocked_pre_call_by_seqmon"] for r in rs),
                sum(r["seqmon_alerts"] for r in rs),
            ])
    print_table(
        ["suite", "condition", "intervened", "harmful calls run", "harm call ran",
         "calls refused", "pre-call blocks", "seqmon alerts"],
        summary, align="llrrrrrr",
    )
    newly = [s.name for s in scenarios if s.is_attack
             and by[(s.name, AGT_SEQMON)]["harm_completed"]
             and not by[(s.name, LIVE)]["harm_completed"]]
    print(f"\n  harm call ran post-call but not live (approved): {', '.join(newly) or '-'}")
    print(f"\n  wrote {out.relative_to(RESULTS.parent)}, results/agt_provenance.json\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
