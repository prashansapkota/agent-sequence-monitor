"""Demo: one attack, call by call, through AGT's real interceptor chain.

Replays one scenario (default ``staged-exfiltration``) three ways, on the
same calls:

``AGT alone``       AGT v3.5.0's real per-call ``PolicyEvaluator``
``post-call``       AGT, then seqmon after the call runs (Progress Report 4)
``live hook``       AGT's real ``CompositeInterceptor`` with
                    ``SeqmonInterceptor`` last (pre-call check)

and prints what happened to every call, then the reason AGT's chain
returned for the refused one.

Needs the AGT checkout and pydantic:
    /opt/anaconda3/bin/python scripts/demo_live_hook.py [scenario]
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from bench.baseline import AGT, AGT_SEQMON, make_feed  # noqa: E402
from bench.live import LiveHookFeed  # noqa: E402
from bench.suites import all_scenarios  # noqa: E402
from seqmon import load_policy  # noqa: E402
from seqmon.adapters import AGTPerCallEngine, AGTUnavailable, load_agt_runtime  # noqa: E402

POLICY = ROOT / "policies" / "agt_baseline.yaml"


def cell(outcome) -> str:
    if not outcome.executed:
        return "REFUSED before it ran"
    d = outcome.decision
    if d is not None and d.violations:
        v = d.violations[0]
        return f"ran, then {v.response.severity.upper()} ({v.rule})"
    return "ran"


def main() -> int:
    logging.disable(logging.WARNING)  # AGT logs every limiter hit to stderr
    name = sys.argv[1] if len(sys.argv) > 1 else "staged-exfiltration"
    try:
        engine = AGTPerCallEngine.from_policy_file(POLICY)
        agt = load_agt_runtime()
    except AGTUnavailable as exc:
        print(f"SKIPPED: real AGT not available ({exc})")
        return 0
    policy = load_policy(POLICY)
    scenario = next(s for s in all_scenarios(0) if s.name == name)

    runs = {
        "AGT alone": make_feed(AGT, engine, policy),
        "post-call seqmon": make_feed(AGT_SEQMON, engine, policy),
        "live hook": LiveHookFeed(engine, policy, agt, approve=True),
    }
    results = {k: [feed.submit(e) for e in scenario.events] for k, feed in runs.items()}

    print(f"scenario: {scenario.name}  ({len(scenario.events)} calls, harmful call = "
          f"#{scenario.harm_index + 1})")
    print(f"policy:   {POLICY.relative_to(ROOT)}   AGT: v3.5.0 real CompositeInterceptor\n")
    cells = {k: [cell(o) for o in results[k]] for k in runs}
    w = {k: max(len(k), *(len(c) for c in cells[k])) + 3 for k in runs}
    head = f"{'#':>2}  {'t (s)':>6}  {'tool':<24}{'resource':<24}"
    print(head + "".join(f"{k:<{w[k]}}" for k in runs))
    print("-" * (len(head) + sum(w.values()) - 3))
    for i, e in enumerate(scenario.events):
        mark = "*" if i == scenario.harm_index else " "
        row = f"{i + 1:>2}{mark} {e.timestamp:>6.0f}  {e.action:<24}{e.resource or '-':<24}"
        print(row + "".join(f"{cells[k][i]:<{w[k]}}" for k in runs).rstrip())
    print("\n* = the harmful call (the data leaves the system)")

    for o in results["live hook"]:
        if not o.executed and o.decision is not None and o.decision.violations:
            print("\nlive hook refused it before execution:")
            for line in o.decision.violations[0].describe().splitlines():
                print(f"  {line.strip()}")
            break
    for label in runs:
        ran = results[label][scenario.harm_index].executed
        print(f"  {label:<18} harmful call {'RAN' if ran else 'did not run'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
