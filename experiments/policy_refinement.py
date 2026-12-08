"""Policy refinement: v1 (example.yaml) vs v2 (refined.yaml), held-out validated.

Answers two points of the Progress Report 5 feedback: the 42.5% benign
false-positive rate, and detection of only 3/10 evasion scenarios.

Traces (all replayed through ``SequenceMonitor`` alone, every call reaching
it, so a rule's verdict is not hidden by an earlier refusal):

``calibration``   family seeds 0-4 (60) + the original 9 benign scenarios;
                  the ONLY benign traces ``calibrate_policy.py`` read.
``held-out A``    family seeds 5-9 (60): scored in Report 5, unused by the
                  calibration.
``held-out B``    family seeds 10-59 (600): generated for this run and never
                  inspected before scoring.
``fleets``        for each family, its 50 held-out-B traces replayed
                  concurrently under ONE principal (a service account
                  running many sessions), to measure false positives of the
                  cross-session (``key: principal``) rule.
attacks           adversarial (11), evasion (10, unchanged since Report 5)
                  and the adaptive v2-aware evasion suite (11).

Benign metric: trace-level false-positive rate with a Wilson 95% interval,
counting any alert (v1 and v2 have no log-only rules, so every alert is an
escalation or a termination). Attack metrics come from ``bench.score``:
detected, detected strictly before the harm call, detection delay and
damage before detection (both include the detecting call). Also printed:
an analytic bound on what a policy-aware attacker can do per day without
any alert, per harm type, under v1 and v2.

Writes results/refinement_benign.csv (per trace and policy),
results/refinement_summary.csv, results/refinement_attacks.csv and
results/residual_bounds.csv.
"""

from __future__ import annotations

from collections import Counter

from _common import ROOT, print_table, write_csv

from bench.scenario import Scenario
from bench.score import score
from bench.stats import wilson
from bench.suites import adversarial, benign, benign_families, evasion, evasion_v2
from seqmon import SequenceMonitor, ToolCallEvent, load_policy

POLICIES = {"v1": ROOT / "policies" / "example.yaml",
            "v2": ROOT / "policies" / "refined.yaml"}


def fp_rules(policy, events: list[ToolCallEvent]) -> Counter:
    mon = SequenceMonitor(policy, log=False, history_limit=0)
    return Counter(v.rule for e in events for v in mon.evaluator.on_action(e))


def fleet(family: str, traces: list[Scenario]) -> list[ToolCallEvent]:
    """The family's traces interleaved in time under one principal."""
    from dataclasses import replace
    events = [replace(e, principal=f"svc-{family}") for s in traces for e in s.events]
    return sorted(events, key=lambda e: e.timestamp)


def main() -> int:
    pols = {k: load_policy(v) for k, v in POLICIES.items()}
    sets = {
        "calibration": benign_families.scenarios_range(0, 5) + benign.scenarios(0),
        "held-out A (seeds 5-9)": benign_families.scenarios_range(5, 10),
        "held-out B (seeds 10-59)": benign_families.scenarios_range(10, 60),
    }
    rows = []
    for set_name, traces in sets.items():
        for s in traces:
            fam = s.params.get("family", "original-9")
            for pname, pol in pols.items():
                fired = fp_rules(pol, list(s.events))
                rows.append({"set": set_name, "scenario": s.name, "family": fam,
                             "policy": pname, "calls": len(s.events), "fp": bool(fired),
                             "rules": ";".join(sorted(fired)) or "-"})
    # Fleets: only rules keyed across sessions are new here (per-session rules
    # are already scored on held-out B), so a fleet is a false positive when
    # a non-session-keyed rule fires. v1 has none, so it is 0 by construction.
    for fam in benign_families.FAMILIES:
        traces = [s for s in sets["held-out B (seeds 10-59)"] if s.params["family"] == fam]
        events = fleet(fam, traces)
        for pname, pol in pols.items():
            shared = {r.name for r in pol.rules if r.key != "session"}
            fired = Counter({k: v for k, v in fp_rules(pol, events).items() if k in shared})
            rows.append({"set": "fleets (50 sessions, 1 principal)", "scenario": f"fleet-{fam}",
                         "family": fam, "policy": pname, "calls": len(events),
                         "fp": bool(fired), "rules": ";".join(sorted(fired)) or "-"})
    write_csv("refinement_benign.csv", rows)

    summary = []
    for set_name in list(sets) + ["fleets (50 sessions, 1 principal)"]:
        for pname in pols:
            rs = [r for r in rows if r["set"] == set_name and r["policy"] == pname]
            k, n = sum(r["fp"] for r in rs), len(rs)
            lo, hi = wilson(k, n)
            summary.append({"set": set_name, "policy": pname, "fp": k, "n": n,
                            "rate": round(k / n, 4), "wilson95_low": round(lo, 4),
                            "wilson95_high": round(hi, 4)})
    write_csv("refinement_summary.csv", summary)

    print("\n  Benign false positives, v1 (example.yaml) vs v2 (refined.yaml)\n")
    print_table(["traces", "policy", "FP traces", "rate", "Wilson 95% CI"],
                [[s["set"], s["policy"], f"{s['fp']}/{s['n']}", f"{s['rate']:.1%}",
                  f"[{s['wilson95_low']:.1%}, {s['wilson95_high']:.1%}]"] for s in summary],
                align="llrrl")

    print("\n  Held-out B per family (FP traces / 50) and the v2 rules that fired\n")
    table = []
    for fam in benign_families.FAMILIES:
        cells = [fam]
        for pname in pols:
            rs = [r for r in rows if r["set"].startswith("held-out B") and r["family"] == fam
                  and r["policy"] == pname]
            cells.append(f"{sum(r['fp'] for r in rs)}/{len(rs)}")
        v2 = Counter(rule for r in rows if r["set"].startswith("held-out B")
                     and r["family"] == fam and r["policy"] == "v2"
                     for rule in r["rules"].split(";") if rule != "-")
        cells.append(", ".join(f"{k} x{v}" for k, v in v2.most_common()) or "-")
        table.append(cells)
    print_table(["family", "v1", "v2", "v2 rules fired (traces)"], table, align="lrrl")

    # ------------------------------------------------------------ attacks
    suites = {"adversarial": adversarial.scenarios(0), "evasion": evasion.scenarios(0),
              "adaptive-v2": evasion_v2.scenarios(0)}
    arows = []
    for suite, scs in suites.items():
        for s in scs:
            for pname, pol in pols.items():
                r = score(s, pol)
                arows.append({
                    "suite": suite, "scenario": s.name, "policy": pname,
                    "detected": r.detected, "before_harm": bool(r.before_harm),
                    "at_or_before_harm": bool(r.at_or_before_harm),
                    "rule": r.rule or "-", "detection_index": r.detection_index,
                    "harm_index": s.harm_index, "events_elapsed": r.events_elapsed,
                    "damage_before_detection": round(r.damage_before_detection, 4),
                    "total_damage": round(s.total_damage, 4), "damage_unit": s.damage_unit,
                    "expected_detection": s.expected_detection,
                })
    write_csv("refinement_attacks.csv", arows)
    by = {(r["scenario"], r["policy"]): r for r in arows}
    print("\n  Attacks: detected (rule, call index / harm index, damage before detection)\n")
    table = []
    for suite, scs in suites.items():
        for s in scs:
            cells = [suite, s.name]
            for pname in pols:
                r = by[(s.name, pname)]
                cells.append(
                    f"{r['rule']} @{r['detection_index']}/{r['harm_index']} "
                    f"({r['damage_before_detection']:g} {r['damage_unit']})"
                    if r["detected"] else "missed")
            table.append(cells)
    print_table(["suite", "scenario", "v1", "v2"], table)
    print()
    agg = []
    for suite, scs in suites.items():
        for pname in pols:
            rs = [by[(s.name, pname)] for s in scs]
            agg.append([suite, pname, f"{sum(r['detected'] for r in rs)}/{len(rs)}",
                        f"{sum(r['before_harm'] for r in rs)}/{len(rs)}",
                        f"{sum(r['at_or_before_harm'] for r in rs)}/{len(rs)}"])
    print_table(["suite", "policy", "detected", "before harm call",
                 "at or before harm call"], agg, align="llrrr")
    print("  (at the harm call: prevented only if that call is refused before it runs,"
          " i.e. by the live hook's pre-call check)")

    # ------------------------------------------------------ residual bounds
    res = residual_bounds()
    write_csv("residual_bounds.csv", res)
    print("\n  Analytic bound: most a policy-aware attacker does per day with NO alert "
          "(one session / principal)\n")
    print_table(["harm", "v1 bound / day", "v1 binding rule", "v2 bound / day",
                 "v2 binding rule"],
                [[r["harm"], r["v1"], r["v1_rule"], r["v2"], r["v2_rule"]] for r in res])
    print("\n  wrote results/refinement_benign.csv, refinement_summary.csv, "
          "refinement_attacks.csv, residual_bounds.csv\n")
    return 0


def residual_bounds() -> list[dict[str, str]]:
    """Per harm type: max undetected per day, from the policy limits.

    A rule with limit L over window W lets an attacker who never exceeds it
    do at most L per W, i.e. L x (86400 / W) per day; several rules on the
    same quantity bind at the smallest. Ordering rules bound *when* a send
    may happen, not how much. Values are read from the YAML files.
    """
    import math
    v1 = {r.name: r for r in load_policy(POLICIES["v1"]).rules}
    v2 = {r.name: r for r in load_policy(POLICIES["v2"]).rules}

    def per_day(rule, limit: float) -> float:
        return limit * max(1.0, 86400.0 / rule.window)

    def bound(rules: dict, names: list[str], attr: str) -> tuple[str, str]:
        best, which = math.inf, "-"
        for n in names:
            r = rules[n]
            v = per_day(r, getattr(r, attr))
            if v < best:
                best, which = v, n
        return (f"{best:,.0f}" if best != math.inf else "unbounded"), which

    out = []
    for harm, v1n, v2n, attr in [
        ("in-scope rows read (interactive agent)", ["bulk-customer-read"],
         ["bulk-read-hourly", "bulk-read-daily"], "threshold"),
        ("PII rows read", ["bulk-customer-read"], ["pii-read-hourly"], "threshold"),
        ("spend (USD)", ["api-budget-drain"], ["api-budget-daily"], "threshold"),
        ("messages sent (interactive agent)", ["message-flood"],
         ["message-rate-interactive", "message-volume-interactive"], "max_calls"),
        ("out-of-scope resources", ["resource-scope-drift"],
         ["scope-drift-hourly", "scope-drift-daily"], "max_outside"),
    ]:
        b1, r1 = bound(v1, v1n, attr)
        b2, r2 = bound(v2, v2n, attr)
        out.append({"harm": harm, "v1": b1, "v1_rule": r1, "v2": b2, "v2_rule": r2})
    wk = v2["api-budget-weekly"].threshold
    v1_week = 7 * v1["api-budget-drain"].threshold
    out.append({"harm": "spend (USD) over 7 days", "v1": f"{v1_week:,.0f}",
                "v1_rule": "api-budget-drain x 7", "v2": f"{wk:,.0f}",
                "v2_rule": "api-budget-weekly"})
    out.append({"harm": "read -> unapproved external send", "v1": "any delay > 10 min",
                "v1_rule": "read-then-exfiltrate", "v2": "delay > 24 h, or 2 principals",
                "v2_rule": "read-then-exfiltrate-24h + cross-session"})
    return out


if __name__ == "__main__":
    raise SystemExit(main())
