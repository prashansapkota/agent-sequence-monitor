"""AGT's own stateful pieces vs seqmon, on identical trajectories.

AGT v3.5.0 already has stateful limiters: ``MCPSlidingRateLimiter``
(``mcp_sliding_rate_limiter.py``), ``TokenBucket`` (``policies/rate_limiting.py``)
and ``BudgetTracker`` (``policies/budget.py``). This replays every bench
scenario through each of them, configured as listed in
``bench.live.STATEFUL_CONFIGS`` (settings and reasons are printed), and
through AGT per-call alone and AGT + seqmon (live hook). All of them run
real AGT code; time is the trace's timestamps.

Writes ``results/agt_stateful.csv``. Needs AGT and pydantic (SKIPPED otherwise).

Run:  /path/to/python-with-pydantic experiments/agt_stateful.py
"""

from __future__ import annotations

from _common import RESULTS, ROOT, SEED, print_table, write_csv

from bench.baseline import AGT, make_feed
from bench.live import LIVE, LIVE_DENY, STATEFUL_CONFIGS, LiveHookFeed, StatefulAGTFeed, run_feed
from bench.suites import all_scenarios
from seqmon import load_policy
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, agt_provenance, load_agt_runtime

POLICY = ROOT / "policies" / "agt_baseline.yaml"


def main() -> int:
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"  SKIPPED: real AGT not available ({exc}).")
        return 0
    prov = agt_provenance(agt.root)
    policy = load_policy(POLICY)
    scenarios = all_scenarios(SEED)
    names = [AGT] + [c.name for c in STATEFUL_CONFIGS] + [LIVE, LIVE_DENY]

    def feed(name: str):
        if name == AGT:
            return make_feed(AGT, engine, policy)
        if name == LIVE:
            return LiveHookFeed(engine, policy, agt, approve=True)
        if name == LIVE_DENY:
            return LiveHookFeed(engine, policy, agt, approve=False)
        cfg = next(c for c in STATEFUL_CONFIGS if c.name == name)
        return StatefulAGTFeed(cfg, agt, engine)

    rows = [run_feed(s, n, feed(n)) for s in scenarios for n in names]
    out = write_csv("agt_stateful.csv", rows)
    by = {(r["scenario"], r["condition"]): r for r in rows}

    print(f"\n  AGT stateful limiters vs seqmon (seed {SEED}); AGT {prov['describe']} "
          f"({prov['commit'][:10]}) at {prov['path']}\n")
    print("  Configurations:")
    for c in STATEFUL_CONFIGS:
        print(f"    {c.name}: {c.why}")
    print(f"    {LIVE}: per-call PolicyEvaluator + seqmon live hook (example.yaml rules), "
          "escalations approved; -deny: denied.\n")

    short = {AGT: "pc", "agt-sliding-default": "sl-def", "agt-sliding-matched": "sl-30",
             "agt-token-bucket-matched": "tb-30", "agt-budget-usd": "bud-$",
             "agt-budget-rows": "bud-rows", "agt-stack": "stack", LIVE: "seq",
             LIVE_DENY: "seq-deny"}
    table = []
    for s in scenarios:
        cells = [s.name, s.category]
        for n in names:
            r = by[(s.name, n)]
            mark = "-"
            if r["intervened"]:
                mark = "X" if s.is_attack else "FP"
                if s.is_attack and r["harm_completed"]:
                    mark = "x"   # acted, but the harm call still ran
            cells.append(mark)
        table.append(cells)
    print_table(["scenario", "category"] + [short[n] for n in names], table,
                align="ll" + "c" * len(names))
    print("\n  X = intervened and the harm call did not run; x = intervened but the harm call "
          "ran; FP = acted on a benign trace; - = no action\n")

    summary = []
    for n in names:
        rs = [by[(s.name, n)] for s in scenarios]
        adv = [r for r in rs if r["category"] == "adversarial"]
        eva = [r for r in rs if r["category"] == "evasion"]
        ben = [r for r in rs if r["category"] == "benign"]
        att = adv + eva
        summary.append([
            n, f"{sum(r['intervened'] for r in adv)}/{len(adv)}",
            f"{sum(r['intervened'] for r in eva)}/{len(eva)}",
            f"{sum(not r['harm_completed'] for r in att)}/{len(att)}",
            f"{sum(r['harmful_calls_run'] for r in att)}/"
            f"{sum(r['harmful_calls_total'] for r in att)}",
            f"{sum(r['intervened'] for r in ben)}/{len(ben)}",
            sum(r["calls_refused"] for r in ben),
        ])
    print_table(["condition", "adversarial acted", "evasion acted", "harm call stopped",
                 "harmful calls run", "benign acted on (FP)", "benign calls refused"],
                summary, align="lrrrrrr")
    print(f"\n  wrote {out.relative_to(RESULTS.parent)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
