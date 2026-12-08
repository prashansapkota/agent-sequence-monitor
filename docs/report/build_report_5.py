"""Build docs/report/Progress_Report_5.docx.

    .venv/bin/python docs/report/build_report_5.py

Reuses the formatting helpers of build_report.py (Progress Report 3). Tables
are read from results/*.csv (agt_live_hook, agt_stateful, backstop_flush,
benign_fp_summary), listings from the repository files, and figures from
docs/report/figures/ (make_figures_5.py, make_screenshots.py), so the report
shows what is in the repository. Narrative sources: WORKLOG.md (2026-11-10),
docs/evidence/2026-11-10/, BUGS.md, OPEN_QUESTIONS.md.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_report import (  # noqa: E402
    BODY_FONT,
    ROOT,
    figure,
    heading,
    para,
    set_run_font,
    setup,
    simple_table,
)

OUT = ROOT / "docs" / "report" / "Progress_Report_5.docx"
FIG = ROOT / "docs" / "report" / "figures"
TEST_LINE = (ROOT / "docs/evidence/screens/tests_5.txt").read_text().splitlines()[1]


def read(name: str) -> list[dict[str, str]]:
    with open(ROOT / "results" / name) as f:
        return list(csv.DictReader(f))


def outcome_rows(name: str, conds: list[tuple[str, str]], cats: tuple[str, ...]) -> list[list[str]]:
    """Per suite and condition: intervened, harmful calls run, harm call ran, refused."""
    data = read(name)
    out = []
    for cat in cats:
        for i, (cond, label) in enumerate(conds):
            rs = [r for r in data if r["category"] == cat and r["condition"] == cond]
            hit = sum(r["intervened"] == "True" for r in rs)
            if cat == "benign":
                run, harm = "–", "–"
            else:
                run = (f"{sum(int(r['harmful_calls_run']) for r in rs):,} / "
                       f"{sum(int(r['harmful_calls_total']) for r in rs):,}")
                harm = f"{sum(r['harm_completed'] == 'True' for r in rs)}/{len(rs)}"
            pre = sum(int(r["calls_blocked_pre_call_by_seqmon"] or 0) for r in rs)
            refused = sum(int(r["calls_refused"]) for r in rs)
            out.append([cat if i == 0 else "", label, f"{hit}/{len(rs)}", run, harm,
                        f"{refused:,}", str(pre)])
    return out


LIVE = [("agt", "AGT alone"), ("agt+seqmon", "seqmon after the call (Report 4)"),
        ("agt+seqmon-live", "seqmon live hook"),
        ("agt+seqmon-live-deny", "seqmon live hook, denied")]

STATEFUL = [
    ("agt", "AGT per-call alone"),
    ("agt-sliding-default", "+ MCPSlidingRateLimiter, defaults"),
    ("agt-sliding-matched", "+ MCPSlidingRateLimiter, matched"),
    ("agt-token-bucket-matched", "+ TokenBucket, matched"),
    ("agt-budget-usd", "+ BudgetTracker, $50/session"),
    ("agt-budget-rows", "+ BudgetTracker, 5,000 rows"),
    ("agt-stack", "AGT stack (all above)"),
    ("agt+seqmon-live", "AGT + seqmon live"),
    ("agt+seqmon-live-deny", "AGT + seqmon live, denied"),
]


def stateful_rows() -> list[list[str]]:
    data = read("agt_stateful.csv")
    out = []
    for cond, label in STATEFUL:
        rs = [r for r in data if r["condition"] == cond]
        att = [r for r in rs if r["category"] != "benign"]
        ben = [r for r in rs if r["category"] == "benign"]
        out.append([
            label,
            f"{sum(r['harm_completed'] == 'False' for r in att)}/{len(att)}",
            f"{sum(int(r['harmful_calls_run']) for r in att):,}",
            f"{sum(r['intervened'] == 'True' for r in ben)}/{len(ben)}",
            f"{sum(int(r['calls_refused']) for r in ben):,}",
        ])
    return out


def benign_rows() -> list[list[str]]:
    names = {"original-9": "original 9", "families-120": "120 family traces", "all": "all 129"}
    out = []
    for r in read("benign_fp_summary.csv"):
        out.append([names.get(r["traces"], r["traces"]), r["system"],
                    f"{r['fp']}/{r['n']}", f"{float(r['rate']) * 100:.1f}%",
                    f"[{float(r['wilson95_low']) * 100:.1f}%, "
                    f"{float(r['wilson95_high']) * 100:.1f}%]"])
    return out


def backstop_rows() -> list[list[str]]:
    out = []
    for r in read("backstop_flush.csv"):
        out.append([r["variant"], r["rule"], f"{int(r['cap']):,}",
                    r["fifo_model_detects_at"] or "missed", r["seqmon_detects_at"] or "missed",
                    r["no_cap_detects_at"] or "missed", f"{int(r['seqmon_peak_retained']):,}"])
    return out


def build() -> Path:
    live = {(r["scenario"], r["condition"]): r for r in read("agt_live_hook.csv")}
    adv = sorted({s for s, _ in live if live[(s, "agt")]["category"] == "adversarial"})
    harm = {c: sum(live[(s, c)]["harm_completed"] == "True" for s in adv) for c, _ in LIVE}
    fam = {(r["traces"], r["system"]): r for r in read("benign_fp_summary.csv")}
    f120 = fam[("families-120", "seqmon")]

    doc = Document()
    setup(doc)
    for line in ("Prashan Sapkota", "Dr. Ning Zhang", "CSCI 412", "Progress Report 5",
                 "November 10, 2026"):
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
         "(AGT). AGT checks each tool call on its own; seqmon keeps per-session state and "
         "enforces sequence rules (cumulative totals, rates, ordering, scope) written in the "
         "same YAML file as AGT's rules. Report 4 compared seqmon with AGT's real per-call "
         "PolicyEvaluator, but seqmon still only saw a call after it had run, and the "
         "comparison left out AGT's own stateful limiters.")
    para(doc,
         "This report covers the two weeks since Report 4 (October 27). Four of Report 4's five "
         "next steps are done. seqmon now runs inside AGT's real interceptor chain and can "
         "refuse a call before it executes. It is compared with AGT's own rate limiters and "
         "budget tracker on the same trajectories. The memory-cap evasion is closed, and every "
         "open bug is fixed. A new 120-trace benign suite also gives the first false-positive "
         "rate with a confidence interval, and that result is not good for the example "
         f"policy: {f120['fp']} of {f120['n']} family traces trip a rule. "
         "The LLM-driven agent has not been started.")

    # 2 ---------------------------------------------------------------------
    heading(doc, "2. Work Completed")
    para(doc, "Report 4's next steps against what was delivered.", lead=False)
    simple_table(doc, ["Planned in Report 4", "Status on November 10"], [
        ["1. Fix float drift (BUG-001/002) and BUG-003, 004, 005, 007",
         "Done, plus BUG-009 and BUG-010. 0 expected-failure tests remain."],
        ["2. Larger benign suite, FP rate with a confidence interval",
         "Done: 12 workload families × 10 seeded traces, Wilson 95% intervals."],
        ["3. Live AGT hook; compare with AGT's stateful limiters",
         "Done: seqmon is the last interceptor in AGT's real CompositeInterceptor; "
         "MCPSlidingRateLimiter, TokenBucket and BudgetTracker run on the same traces."],
        ["4. LLM-driven agent", "Not started."],
        ["5. Backstop flush: alert and measure",
         "Done, and closed rather than only alerted: the flush no longer evades."],
    ], [2.9, 3.6])

    n = [0]

    def fig(path: Path, text: str, width: float = 6.0) -> None:
        n[0] += 1
        figure(doc, path, f"Figure {n[0]}.", text, width=width)

    fig(FIG / "screens" / "progress_5.png",
        "What changed in the code since Report 4 (git, run on November 10): 16 existing "
        "files changed (849 lines added) and 11 new files: the live hook, the experiments "
        "and their tests.",
        width=5.0)

    heading(doc, "2.1 A live hook in AGT's interceptor chain", level=2)
    para(doc,
         "SeqmonInterceptor (src/seqmon/adapters/agt_live.py) implements AGT's "
         "ToolCallInterceptor interface and is added last to AGT v3.5.0's real "
         "CompositeInterceptor, so it only sees calls AGT's own interceptors allowed. Each "
         "call now has two steps (Figure 2). Before the tool runs, intercept() builds an "
         "event stamped by the adapter's own clock and runs precheck(), a new read-only "
         "method that answers \u201cwould this call break a rule if it ran?\u201d without "
         "changing any state. A TERMINATE rule refuses the call and ends the session. An "
         "ESCALATE rule asks an approver and refuses if the answer is no. After the tool "
         "returns, complete() commits the real result sizes.")
    fig(FIG / "live_hook_architecture.png",
        "How a tool call flows through AGT's real CompositeInterceptor with seqmon last. "
        "Red paths refuse the call before the tool runs; blue paths read and update "
        "seqmon's per-session state.")
    para(doc,
         "Figure 3 is the decision code itself. Lines 295\u2013311 are the new part: the "
         "pre-call check, then terminate or ask for approval. Line 313 commits the call "
         "only once it is allowed, so a refused call leaves no trace in the session state.")
    fig(FIG / "code" / "intercept.png",
        "SeqmonInterceptor._intercept, the pre-call decision (screenshot of the source file).",
        width=5.6)
    para(doc,
         "Figure 4 shows it working. scripts/demo_live_hook.py replays the "
         "staged-exfiltration attack (read orders, write a report, send it out) through "
         "three setups on the same six calls. AGT alone and Report 4's post-call seqmon "
         "both let the external send run; post-call seqmon can only terminate after the data "
         "has left. Through AGT's real chain with the live hook, the send is refused before "
         "it runs.")
    fig(FIG / "screens" / "demo_live.png",
        "Demo run: the same six calls through AGT alone, post-call seqmon and the live hook.")
    para(doc,
         "This answers two of the open questions. AGT's ToolCallRequest has no session "
         "field, so the session comes from a bound ExecutionContext, then "
         "metadata[\"session_id\"], then agent_id, and a call with none of these is refused. "
         "AGT's post_execute hook could not be used because in v3.5.0 it receives no tool "
         "name and most adapters call it once per model response, so the tool runner calls "
         "complete() directly. Figure 5 is one of the 21 tests for the hook: the external "
         "send is refused pre-call, the session is over, and other sessions are unaffected.")
    fig(FIG / "code" / "live_test.png",
        "A unit test of the live hook (tests/test_agt_live.py).", width=5.4)

    heading(doc, "2.2 AGT's own stateful pieces", level=2)
    para(doc,
         "AGT v3.5.0 already ships three stateful components: MCPSlidingRateLimiter, a "
         "TokenBucket and a BudgetTracker. experiments/agt_stateful.py runs the real classes "
         "on all 30 trajectories, driven by the traces' own timestamps, in six "
         "configurations. These are the constructor defaults, limits matched to seqmon's "
         "rules, and a stack of all of them on top of the per-call evaluator. Each setting "
         "and the reason for it is printed with the results. AGT has no rows budget, so one "
         "configuration reuses BudgetTracker's token counter as a 5,000-row lifetime cap. "
         "Results are in Section 3.")

    heading(doc, "2.3 The backstop flush is closed", level=2)
    para(doc,
         "Report 4 listed a memory-cap evasion: about 1,000 zero-row calls pushed the "
         "damaging reads out of a window's event cap. Each window now keeps what its "
         "aggregate needs. Sum windows skip zero-valued events. When they are still full, "
         "they merge the oldest events into coarse time buckets instead of dropping them "
         "(Figure 6), so the total never under-counts. Distinct windows keep one slot per "
         "resource. When a window first sheds, a BackstopAlert is raised.")
    fig(FIG / "code" / "sum_window.png",
        "Coalescing instead of dropping: _coalesce moves an old event into a bucket and "
        "leaves the running sum unchanged; _evict subtracts a bucket only when it has left "
        "the window.", width=5.4)
    para(doc,
         "experiments/backstop_flush.py tries four flush variants at caps of 10,000 and "
         "1,000 (Figure 7). In every case seqmon now detects at the same call as an uncapped "
         "model; the old shedding missed five of the eight.")
    fig(FIG / "screens" / "backstop_flush.png",
        "Backstop-flush experiment: detecting call per variant (\u2018-\u2019 = never).")

    heading(doc, "2.4 Bugs, tests and a larger benign suite", level=2)
    para(doc,
         "All bugs from the October test pass are fixed. Running sums are now exact decimal "
         "sums, so 500 charges of $0.10 no longer exceed a $50 limit (BUG-001/002). Three "
         "silent configuration errors are now rejected (BUG-003 to BUG-005). Session idleness "
         "is judged on the clock reading, not the event's own stamp (BUG-007/010). Sessions "
         "are swept under memory pressure even without a clock (BUG-009).")
    para(doc,
         "The two new test files hold 45 tests. The property test in Figure 8 generates random "
         "policies and traces and checks that committing a call in two halves gives exactly "
         "the same alerts and state as the old one-step path. Figure 9 is a test run, and "
         f"Figure 10 the full suite: {TEST_LINE}; ruff and mypy are clean.")
    fig(FIG / "code" / "tests.png",
        "Property test (hypothesis): the two-step commit equals the one-step commit.",
        width=4.6)
    fig(FIG / "screens" / "new_tests.png",
        "The new tests passing (first lines of each file shown; totals at the bottom).",
        width=5.6)
    fig(FIG / "screens" / "tests_5.png",
        "Full test suite, lint and type checks after all changes.", width=4.6)
    para(doc,
         "bench/suites/benign_families.py adds 12 workload families for the "
         "reporting/support agent the example policy describes, such as support replies, "
         "ETL syncs, invoice reconciliation and digests. Each family has 10 seeded traces, "
         "18,755 calls in all. The families were written before any trace was scored and "
         "were not tuned afterwards.")

    # 3 ---------------------------------------------------------------------
    heading(doc, "3. Evidence of Progress")
    para(doc,
         "All runs use seed 0 and AGT v3.5.0 (commit 889c70ce5c); the AGT commit and source "
         "file hashes are saved in results/agt_provenance.json. Table 1 compares the live "
         "hook with Report 4's post-call setup on identical trajectories. \u201cHarmful "
         "calls run\u201d counts calls with ground-truth damage that executed; \u201charm "
         "call ran\u201d is whether the scenario's key harmful call (for example the "
         "external send) executed.")
    simple_table(doc, ["Suite", "Condition", "Intervened", "Harmful calls run",
                       "Harm call ran", "Calls refused", "Pre-call blocks"],
                 outcome_rows("agt_live_hook.csv", LIVE, ("adversarial", "evasion", "benign")),
                 [0.85, 2.05, 0.75, 1.0, 0.7, 0.7, 0.65])
    para(doc, "Table 1. Live hook vs post-call seqmon on identical trajectories "
              "(results/agt_live_hook.csv). \u201cDenied\u201d = every escalation is refused.",
         italic=True)
    fig(FIG / "live_hook.png",
        f"Adversarial scenarios whose harmful call still ran: {harm['agt']}/11 with AGT "
        f"alone, {harm['agt+seqmon']}/11 with post-call seqmon, "
        f"{harm['agt+seqmon-live']}/11 with the live hook and "
        f"{harm['agt+seqmon-live-deny']}/11 when escalations are denied.")
    para(doc,
         "The live hook stops the external send in read-then-send, staged-exfiltration and "
         "diluted-exfiltration, which post-call seqmon could only flag after the data had "
         "left. It changes nothing on the benign traces: all 57 refusals there come from "
         "AGT's own 1,000-row cap.")
    fig(FIG / "screens" / "agt_live_hook.png",
        "The live-hook experiment's summary, from the terminal.")
    simple_table(doc, ["Condition", "Harm call stopped", "Harmful calls run",
                       "Benign acted on", "Benign calls refused"],
                 stateful_rows(), [2.6, 1.0, 1.0, 1.0, 1.0])
    para(doc, "Table 2. AGT's stateful components vs AGT + seqmon over 21 attack and 9 benign "
              "traces (results/agt_stateful.csv). Every \u201c+\u201d row also runs the "
              "per-call evaluator.", italic=True)
    fig(FIG / "stateful.png",
        "Table 2 as a chart: 21 attack traces (11 adversarial and 10 evasion) and 9 "
        "benign traces, all run with real AGT code.")
    para(doc,
         "Each AGT component alone stops at most 6 of 21 harmful calls. Stacked together they "
         "stop 11 and run fewer harmful calls overall (786 against 1,478 for seqmon with "
         "denial). They pay for it on benign work: 4 of 9 benign traces and 848 benign calls "
         "refused, because the row budget is a lifetime cap with no window. seqmon with "
         "denial stops 14 of 21, and its benign refusals are only AGT's per-call ones.")
    fig(FIG / "screens" / "agt_stateful.png",
        "AGT's stateful limiters against AGT + seqmon, from the terminal.")
    simple_table(doc, ["Flush variant", "Rule", "Cap", "Before fix", "seqmon now",
                       "No cap", "Peak kept"],
                 backstop_rows(), [1.85, 1.35, 0.55, 0.65, 0.7, 0.55, 0.65])
    para(doc,
         "Table 3. The call index at which each variant is detected (\u201cmissed\u201d = "
         "never). \u201cBefore fix\u201d is a 20-line model of the old oldest-first "
         "shedding. It reproduces the recorded miss on the suite's own trace. The evasion "
         "suite now has 3 of 10 detected, up from 2.", italic=True)
    simple_table(doc, ["Traces", "System", "FP traces", "Rate", "Wilson 95% CI"],
                 benign_rows(), [1.5, 1.0, 0.9, 0.7, 1.5])
    para(doc, "Table 4. Trace-level false positives with Wilson 95% intervals "
              "(results/benign_fp_summary.csv). \u201ccombined\u201d = AGT per-call, then "
              "seqmon on permitted calls. Traces of one family share a generator, so they are "
              "not independent draws from all benign work.", italic=True)
    fig(FIG / "benign_fp.png",
        "False-positive rate per benign family. seqmon is clean on the original 9 and on "
        "on-call, LLM-summary and multi-day work, but fires on every support trace.")

    # 4 ---------------------------------------------------------------------
    heading(doc, "4. Challenges")
    para(doc,
         f"The false-positive rate is high. On the new families seqmon flags {f120['fp']} of "
         f"{f120['n']} traces ({float(f120['rate']) * 100:.1f}%, 95% CI "
         f"{float(f120['wilson95_low']) * 100:.1f}–{float(f120['wilson95_high']) * 100:.1f}%), "
         "while AGT's per-call rules flag none. Most of it is one rule: read-then-exfiltrate "
         "fires on every support trace, because emailing a customer minutes after reading "
         "their order looks exactly like reading data and sending it out. The bulk-read "
         "threshold also trips on ETL and invoice work. The original 9 benign scenarios "
         "were written alongside the rules, which is why they showed 0/9. Fixing this needs "
         "information the traces lack, such as whether a recipient is external, or "
         "thresholds set per workload. Any change will be checked on a fresh seed set, not "
         "the 120 traces it was tuned on.", lead=True)
    para(doc,
         "AGT's own pieces are stronger than expected. Stacked, AGT's limiters run fewer "
         "harmful calls than seqmon. seqmon's advantage is in what it can express (ordering, "
         "scope, windowed totals) and in a lower false-positive cost on the 9 original benign "
         "traces, not in raw blocking. That claim will be re-checked on the family suite.",
         lead=True)
    para(doc,
         "Result-size rules still act one call late. The pre-call check can only decide a "
         "rule whose quantity is known before the call runs. Rows returned are only known "
         "afterwards, so the query that crosses a row threshold still runs. The live hook "
         "removes the gap for ordering, rate, scope and distinct rules and for declared "
         "charges, but not for rows read.", lead=True)
    para(doc,
         "Most evasions still succeed. seqmon catches 3 of 10 evasion scenarios. Splitting "
         "across sessions, hopping windows and staying just under thresholds are limits of "
         "fixed-threshold, per-session rules.", lead=True)

    # 5 ---------------------------------------------------------------------
    heading(doc, "5. Next Steps")
    steps = [
        ("False positives. ",
         "Scope read-then-exfiltrate to external recipients (add a recipient attribute) and "
         "test per-workload thresholds; score any change on a new seed set and on the "
         "unchanged attack suites."),
        ("LLM-driven agent. ",
         "Record trajectories from an LLM agent using mock tools in the existing scenario "
         "format and run them through the live-hook experiment."),
        ("Fair stateful comparison on the families. ",
         "Run AGT's stateful stack on the 120 benign family traces so both systems' "
         "false-positive cost is measured on the same broader workload."),
        ("Cross-session correlation. ",
         "Prototype an agent-level key so the session-split evasion can be detected."),
    ]
    for i, (lead, text) in enumerate(steps, 1):
        p = para(doc, text, bold_lead=f"{i}. {lead}")
        p.paragraph_format.left_indent = Inches(0.25)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT))
    return OUT


if __name__ == "__main__":
    print(build())
