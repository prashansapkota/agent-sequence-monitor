"""Build docs/report/Progress_Report_4.docx.

    .venv/bin/python docs/report/build_report_4.py

Reuses the formatting helpers of build_report.py (Progress Report 3). Tables
are read from results/agt_baseline.csv, listings from the repository files,
and figures from docs/report/figures/ (make_figures_4.py, make_screenshots.py),
so the report shows what is in the repository. Sources: results/agt_baseline.csv,
docs/evidence/agt_baseline_output.txt, docs/evidence/screens/*.txt, BUGS.md, WORKLOG.md.
"""

from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_report import (  # noqa: E402
    BODY_FONT,
    ROOT,
    code_block,
    figure,
    heading,
    listing_caption_above,
    para,
    set_run_font,
    setup,
    simple_table,
)

OUT = ROOT / "docs" / "report" / "Progress_Report_4.docx"
FIG = ROOT / "docs" / "report" / "figures"

# Filled in from the final verification run (docs/evidence/screens/tests.txt).
TEST_LINE = (ROOT / "docs/evidence/screens/tests.txt").read_text().splitlines()[1]


def baseline_rows() -> list[dict[str, str]]:
    with open(ROOT / "results" / "agt_baseline.csv") as f:
        return list(csv.DictReader(f))


def suite_table() -> list[list[str]]:
    rows = baseline_rows()
    names = {"agt": "AGT alone", "agt+seqmon": "AGT + seqmon",
             "agt+seqmon-deny": "AGT + seqmon, deny"}
    out = []
    for cat in ("adversarial", "evasion", "benign"):
        for cond, label in names.items():
            rs = [r for r in rows if r["category"] == cat and r["condition"] == cond]
            hit = sum(r["intervened"] == "True" for r in rs)
            if cat == "benign":
                exp, cost, harm = "–", "–", "–"
            else:
                exp = f"{sum(float(r['records_before']) for r in rs):,.0f}"
                cost = f"${sum(float(r['cost_before']) for r in rs):,.2f}"
                harm = f"{sum(r['harm_completed'] == 'True' for r in rs)}/{len(rs)}"
            refused = sum(int(r["calls_refused"]) for r in rs)
            out.append([cat if cond == "agt" else "", label, f"{hit}/{len(rs)}", exp, cost,
                        harm, f"{refused:,}"])
    return out


def delays() -> list[float]:
    """Detection delays (calls) of AGT + seqmon over the adversarial suite, sorted."""
    ds = [float(r["detection_delay_steps"]) for r in baseline_rows()
          if r["category"] == "adversarial" and r["condition"] == "agt+seqmon"
          and r["detection_delay_steps"]]
    return sorted(ds)


def require_excerpt() -> list[str]:
    """The require branch of _check_ordering in src/seqmon/evaluator.py."""
    src = (ROOT / "src/seqmon/evaluator.py").read_text().splitlines()
    i = next(k for k, ln in enumerate(src) if "if rule.mode == ORDER_REQUIRE:" in ln
             and src[k + 1].strip().startswith("if event.action == rule.before"))
    j = next(k for k in range(i, len(src)) if src[k].strip() == "return 0.0, False")
    return [ln[4:] for ln in src[i: j + 1]]


def yaml_excerpt() -> list[str]:
    lines = (ROOT / "policies/examples/required_approval.yaml").read_text().splitlines()
    start = lines.index("sequence_rules:")
    return [ln for ln in lines[start:] if ln.strip()]


def build() -> Path:
    doc = Document()
    setup(doc)
    for line in ("Prashan Sapkota", "Dr. Ning Zhang", "CSCI 412", "Progress Report 4",
                 "October 27, 2026"):
        para(doc, line, space_after=0)
    t = para(doc, "", align=WD_ALIGN_PARAGRAPH.CENTER)
    t.paragraph_format.space_before = Pt(12)
    t.paragraph_format.space_after = Pt(12)
    r = t.add_run("Detecting Cumulative Policy Violations in Autonomous AI Agents")
    r.bold = True
    set_run_font(r, BODY_FONT, 12)

    # 1 ---------------------------------------------------------------------
    heading(doc, "1. Project Overview")
    para(doc,
         "seqmon is a Python monitor that runs beside the Microsoft Agent Governance Toolkit "
         "(AGT). AGT checks each tool call on its own and keeps no memory between calls, so it "
         "cannot see harm that is spread across many allowed calls: a bulk export built from "
         "small reads, a budget drained by small charges, or data read and then sent out. "
         "seqmon keeps per-session state and enforces sequence rules written in the same YAML "
         "file as AGT's own rules.")
    para(doc,
         "This report covers the three weeks since Progress Report 3 (October 6). The main "
         "change answers the most important feedback on the earlier reports: the per-call "
         "comparison is no longer simulated. AGT's real PolicyEvaluator (v3.5.0) now runs on "
         "the same 30 trajectories as seqmon, and I measure records and dollars exposed before "
         "the first intervention, the detection delay, and whether the harmful call still ran. "
         "I also added the missing ordering form from the proposal (“B must be preceded "
         "by A”) and fixed two of the open bugs.")

    # 2 ---------------------------------------------------------------------
    heading(doc, "2. Work Completed")
    para(doc, "Report 3's plan against what was delivered.", lead=False)
    simple_table(doc, ["Planned in Report 3", "Status on October 27"], [
        ["1. Ordering “B must be preceded by A”; BUG-006; backstop-flush policy",
         "Ordering done (mode: require, O(1) state, oracle-checked). BUG-006 done. "
         "Backstop-flush policy not started."],
        ["2. Real AGT baseline on identical trajectories, damage metrics",
         "Done: real PolicyEvaluator on all 30 scenarios, three conditions, metrics defined "
         "in code."],
        ["3. Response hooks wired to a live AGT interceptor",
         "Not done. Still blocked on open questions 2–5 (AGT version, session id source)."],
        ["4. LLM agent harness; larger benign suite",
         "Not started."],
        ["5. Open bugs; comparison with AGT's stateful limiters",
         "BUG-006 and BUG-008 fixed. BUG-001/002 (float drift) and the limiter comparison "
         "still open."],
    ], [2.9, 3.6])

    heading(doc, "2.1 A real AGT baseline", level=2)
    para(doc,
         "AGTPerCallEngine (src/seqmon/adapters/agt_real.py) implements seqmon's PerCallEngine "
         "interface by calling AGT's own PolicyEvaluator, loaded straight from the AGT v3.5.0 "
         "source. The loader is lazy, so seqmon itself still depends only on PyYAML; without "
         "an AGT checkout it raises AGTUnavailable and the experiment is skipped. The existing "
         "compatibility check still reports 36 calls compared and 0 disagreements between my "
         "earlier stand-in engine and the real one (Figure 5).")
    para(doc,
         "The policy policies/agt_baseline.yaml holds three realistic AGT per-call rules "
         "(block shell and code execution, deny the credential and token tables, deny any "
         "single call over 1,000 rows) and, under sequence_rules, a verbatim copy of the "
         "sequence rules used by all earlier experiments; a test checks that both parse to "
         "the same rules. experiments/agt_baseline.py then runs every scenario three times on "
         "the identical trajectory: AGT alone, AGT plus seqmon with escalations approved, and "
         "AGT plus seqmon with escalations denied.")
    para(doc,
         "The metrics are defined in bench/baseline.py, which answers the proposal feedback "
         "that damage-before-detection was undefined. An intervention is the first call that "
         "AGT refuses or that seqmon flags ESCALATE or TERMINATE. Detection delay is the number "
         "of calls (and seconds) from the scenario's first harmful call to that intervention. "
         "Exposure is the records and dollars of calls that actually ran, up to and including "
         "the intervention call, because seqmon sees a call only after AGT has allowed it. I "
         "also record calls refused and whether the scenario's harmful call (for example the "
         "external send) ran.")

    heading(doc, "2.2 Required-predecessor ordering", level=2)
    para(doc,
         "The proposal listed two ordering forms and only “B must never follow A” "
         "existed. A rule with mode: require now fires when B happens without an A in the "
         "previous window in the same session, for example a refund with no manager approval "
         "in the last hour (Listing 1). The state is one timestamp per rule and session "
         "(Listing 2) rather than a queue of events. The naive reference evaluator implements "
         "the same rule, and the property test that compares the incremental evaluator with it "
         "now generates rules in both modes. Existing forbid rules are unchanged.")
    listing_caption_above(doc, "Listing 1.", "A required-predecessor rule "
                          "(policies/examples/required_approval.yaml).")
    code_block(doc, yaml_excerpt())
    listing_caption_above(doc, "Listing 2.", "The require branch of _check_ordering "
                          "(src/seqmon/evaluator.py).")
    code_block(doc, require_excerpt())

    heading(doc, "2.3 Bug fixes and process", level=2)
    para(doc,
         "BUG-006 was the most serious open bug: a rule that needs more events than the "
         "per-window memory cap can never fire, and nothing said so. The monitor now refuses "
         "such a policy when it is built (rate, count, distinct and scope limits at or above "
         "the cap). BUG-008 (an idle timeout of NaN was accepted) is also fixed. I worked in "
         "two passes: an implementation pass, then a separate test pass that re-ran every "
         "claim, recomputed four scenarios by hand (all matched the experiment exactly) and "
         "added 56 adversarial tests, followed by a final review. All six earlier result "
         "files (detection, damage, threshold sweep, "
         "ablation, cross-check, suite results) are byte-identical before and after the "
         "changes, so the new features did not move any earlier number.")

    # 3 ---------------------------------------------------------------------
    heading(doc, "3. Evidence of Progress")
    para(doc,
         "Table 1 is the suite summary from results/agt_baseline.csv. On the 11 attacks, AGT "
         "alone intervened in 2 (both through the secret-table rule) and let 10 harmful calls "
         "run; with seqmon every attack was intervened in. Summed over the suite, records read "
         "before intervention fell from 32,761 to 8,406 and dollars spent from $200.40 to "
         "$50.90 (when a condition never intervened, the whole trace counts, so most of the "
         "AGT-alone total is complete traces). When escalations are denied, only 2 harmful "
         "calls run. The benign “3/9” is the same in every condition because all of "
         "those interventions are refusals by AGT's per-call 1,000-row cap; seqmon raised no "
         "alert on any benign trace. The median detection delay with seqmon is "
         f"{statistics.median(delays()):g} calls after the first harmful call (mean "
         f"{statistics.mean(delays()):.1f}, pulled up by budget-drain, where 100 small "
         "charges are needed to cross the $50 limit).")
    para(doc, "Table 1. Real AGT alone vs AGT + seqmon, identical trajectories (seed 0).",
         space_after=3).runs[0].bold = True
    simple_table(doc, ["Suite", "Condition", "Intervened", "Records before",
                       "$ before", "Harm ran", "Calls refused"],
                 suite_table(), [0.95, 1.45, 0.85, 0.95, 0.8, 0.7, 0.8])
    figure(doc, FIG / "agt_exposure.png", "Figure 1.",
           "Customer records read before the first intervention, per adversarial scenario "
           "that reads records. Generated from results/agt_baseline.csv by make_figures_4.py.")
    figure(doc, FIG / "agt_outcomes.png", "Figure 2.",
           "Adversarial suite: scenarios intervened in, and scenarios whose harmful call "
           "still ran, under each condition.")
    figure(doc, FIG / "screens" / "agt_baseline.png", "Figure 3.",
           "Terminal output of experiments/agt_baseline.py (per-suite summary). The full "
           "per-scenario table is in docs/evidence/agt_baseline_output.txt.", width=6.5)
    figure(doc, FIG / "screens" / "tests.png", "Figure 4.",
           f"Test suite, lint and type check on October 27 ({TEST_LINE}). Skipped tests "
           "need AGT's pydantic dependency and pass under the AGT environment.", width=5.5)
    figure(doc, FIG / "screens" / "agt_compat.png", "Figure 5.",
           "scripts/check_agt_compat.py against the AGT v3.5.0 source: the real "
           "PolicyEvaluator and seqmon's engine agree on all 36 calls.", width=6.5)
    figure(doc, FIG / "screens" / "progress.png", "Figure 6.",
           "Files changed since Progress Report 3 (commit 305deb3); new files are marked ??.",
           width=6.0)

    # 4 ---------------------------------------------------------------------
    heading(doc, "4. Challenges")
    para(doc,
         "Detection still comes one call late. seqmon only sees calls that AGT has already "
         "allowed, so the call that crosses a threshold runs. With escalations approved, 6 of "
         "11 harmful calls still run: in four the escalation was approved and the session went "
         "on (denying it stops them), and in two (read-then-send, staged-exfiltration) the "
         "tripping call is the external send itself, so even denial is too late. Stopping "
         "those needs a pre-call hook, and a pre-call hook cannot see result sizes, which "
         "AGT's request does not carry (open question 5).", lead=True)
    para(doc,
         "The baseline depends on the per-call policy I wrote. AGT alone catches 2 of 11 "
         "attacks only because of the secret-table rule; a different AGT policy would give a "
         "different number. AGT conditions test one field, so the 1,000-row cap applies to "
         "every tool, and it refused 57 calls in three benign traces. The context AGT sees is "
         "built by my adapter, since AGT defines no session id or timestamp field; this is "
         "the real evaluator, not a live hook into AGT's interceptor chain.", lead=True)
    para(doc,
         "Most evasions still succeed. seqmon intervenes in 2 of 10 evasion scenarios. The "
         "rest stay just under thresholds, hop windows, split across sessions or pad the "
         "window past the memory cap; these are limits of fixed-threshold, per-session rules "
         "and remain in OPEN_QUESTIONS.md.", lead=True)
    para(doc,
         "Time ran out for the float fix. BUG-001/002 (500 charges of $0.10 sum to "
         "50.00000000000044, so a $50 limit fires early) are still open, as are BUG-003 to "
         "BUG-005 (small validation gaps) and BUG-007 (a lagging clock). The test pass also "
         "found BUG-010: when a clock runs ahead of the "
         "event timestamps, the idle sweep can drop a live session and with it a stored "
         "approval, so a required-predecessor rule fires on a legitimate refund. It needs a "
         "configured clock (the default has none) and shares its cause with BUG-007. All of "
         "these are kept as strict expected-failure tests, so they will flag the fix when it "
         "lands.", lead=True)

    # 5 ---------------------------------------------------------------------
    heading(doc, "5. Next Steps")
    steps = [
        ("Float drift and validation bugs. ",
         "Fix BUG-001/002 with exact accounting (math.fsum or integer minor units) and close "
         "BUG-003 to BUG-005 and BUG-007."),
        ("Benign suite and false-positive rate. ",
         "Grow the benign suite well past 9 scenarios so a false-positive rate with a "
         "confidence interval can be reported for both AGT's per-call cap and seqmon."),
        ("Live AGT hook. ",
         "Place seqmon as the last interceptor in AGT's CompositeInterceptor with a clock, "
         "and compare against AGT's own stateful limiters (MCPSlidingRateLimiter, "
         "BudgetTracker) on the same trajectories."),
        ("LLM-driven agent. ",
         "Record trajectories from an LLM agent using mock tools in the existing scenario "
         "format and run them through the baseline experiment."),
        ("Backstop flush. ",
         "Alert when a window starts shedding events at the memory cap, and measure whether "
         "the backstop-flush evasion is then caught."),
    ]
    for i, (lead, text) in enumerate(steps, 1):
        p = para(doc, text, bold_lead=f"{i}. {lead}")
        p.paragraph_format.left_indent = Inches(0.25)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT))
    return OUT


if __name__ == "__main__":
    print(build())
