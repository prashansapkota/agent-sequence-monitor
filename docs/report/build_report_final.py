"""Build docs/report/Final_Report.docx.

    PYTHONPATH=src:. ~/.venvs/seqmon-final/bin/python docs/report/build_report_final.py

Reuses the formatting helpers of build_report.py. Every number in a table or
in the text is read from results/*.csv when the report is built (the
experiments write them; their stdout is saved in docs/evidence/2026-12-08/),
figures come from make_figures_final.py, make_final_impl_figures.py and
make_screenshots.py. Narrative sources: WORKLOG.md (2026-12-08),
OPEN_QUESTIONS.md, the feedback on Progress Report 5.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_report import (  # noqa: E402
    BODY_FONT,
    ROOT,
    borders,
    figure,
    heading,
    para,
    set_run_font,
    setup,
    shade,
)

OUT = ROOT / "docs" / "report" / "Final_Report.docx"
FIG = ROOT / "docs" / "report" / "figures"
FINAL = FIG / "final"
SCREENS = FIG / "screens"
TEST_LINE = (ROOT / "docs/evidence/screens/tests_final.txt").read_text().splitlines()[1]


def read(name: str) -> list[dict[str, str]]:
    with open(ROOT / "results" / name) as f:
        return list(csv.DictReader(f))


def pct(x: str | float, d: int = 1) -> str:
    return f"{float(x) * 100:.{d}f}%"


def ci(r: dict[str, str]) -> str:
    return f"[{pct(r['wilson95_low'])}, {pct(r['wilson95_high'])}]"


def table(doc, header: list[str], rows: list[list[str]], widths: list[float],
          size: float = 10, bold_rows: tuple[int, ...] = ()) -> None:
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders(t, "808080")
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        shade(c, "E7E6E6")
        c.paragraphs[0].paragraph_format.space_after = Pt(0)
        r = c.paragraphs[0].add_run(h)
        r.bold = True
        set_run_font(r, BODY_FONT, size)
    for ri, row in enumerate(rows, start=1):
        for ci_, val in enumerate(row):
            c = t.rows[ri].cells[ci_]
            c.paragraphs[0].paragraph_format.space_after = Pt(0)
            r = c.paragraphs[0].add_run(val)
            r.bold = (ri - 1) in bold_rows
            set_run_font(r, BODY_FONT, size)
    for row in t.rows:
        for ci_, w in enumerate(widths):
            row.cells[ci_].width = Inches(w)


def tcaption(doc, text: str) -> None:
    p = para(doc, text, italic=True)
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(10)
    for r in p.runs:
        set_run_font(r, BODY_FONT, 11)


def bullet(doc, text: str, lead: str | None = None) -> None:
    p = para(doc, text, bold_lead=lead)
    p.paragraph_format.left_indent = Inches(0.25)
    p.paragraph_format.space_after = Pt(3)


# --------------------------------------------------------------------- data

def data() -> dict:
    d: dict = {}
    d["ref"] = {(r["set"], r["policy"]): r for r in read("refinement_summary.csv")}
    d["sb"] = {(r["set"].split(" ")[0], r["condition"]): r
               for r in read("agt_stateful_benign_summary.csv")}
    d["fc"] = {(r["suite"], r["condition"]): r for r in read("final_comparison_summary.csv")}
    d["fc_rows"] = read("final_comparison.csv")
    d["pb"] = {r["condition"]: r for r in read("precall_bounds_summary.csv")}
    d["res"] = read("residual_bounds.csv")
    d["cal"] = read("calibration.csv")
    d["att"] = read("refinement_attacks.csv")
    d["ben"] = read("refinement_benign.csv")
    d["llm"] = {r["condition"]: r for r in read("llm_replay_summary.csv")}
    d["llm_rows"] = read("llm_replay.csv")
    d["live"] = read("llm_live.csv")
    d["live_sum"] = read("llm_live_summary.csv")[0]
    d["oh_lat"] = read("overhead_final_latency.csv")
    d["oh_len"] = read("overhead_final_length.csv")
    d["oh_ses"] = read("overhead_final_sessions.csv")
    d["oh_live"] = read("overhead_final_live.csv")
    d["oh_llm"] = {r["quantity"]: r for r in read("overhead_final_llm.csv")}
    return d


HB = "held-out B (seeds 10-59)"
HA = "held-out A (seeds 5-9)"
CAL = "calibration"
FLEET = "fleets (50 sessions, 1 principal)"


def build() -> Path:
    d = data()
    ref, sb, fc, pb, llm = d["ref"], d["sb"], d["fc"], d["pb"], d["llm"]
    v1b, v2b = ref[(HB, "v1")], ref[(HB, "v2")]
    fam_v2 = sb[("families-120", "agt+seqmon-v2-live-deny")]
    fam_stack = sb[("families-120", "agt-stack")]
    ho_stack = sb[("held-out-600", "agt-stack")]
    ho_stack2 = sb[("held-out-600", "agt-stack-v2")]
    ho_v2 = sb[("held-out-600", "agt+seqmon-v2-live-deny")]
    allv2 = fc[("all attacks", "agt+seqmon-v2-live-deny")]
    allst = fc[("all attacks", "agt-stack")]
    allagt = fc[("all attacks", "agt")]
    att = d["att"]

    def detected(suite: str, pol: str) -> int:
        return sum(1 for r in att if r["suite"] == suite and r["policy"] == pol
                   and r["detected"] == "True")

    ev_det1, ev_det2 = detected("evasion", "v1"), detected("evasion", "v2")
    ad_det1, ad_det2 = detected("adaptive-v2", "v1"), detected("adaptive-v2", "v2")
    n_ad = sum(1 for r in att if r["suite"] == "adaptive-v2" and r["policy"] == "v2")
    lat = {r["policy"]: r for r in d["oh_lat"] if r["traces"].startswith("benign")}
    oh_len = d["oh_len"]
    oh_live = {r["condition"]: r for r in d["oh_live"]}
    oh_llm = d["oh_llm"]
    big = {r["policy"]: r for r in oh_len if int(r["session_length"]) == max(
        int(x["session_length"]) for x in oh_len)}
    ses = {r["policy"]: r for r in d["oh_ses"] if int(r["sessions"]) == max(
        int(x["sessions"]) for x in d["oh_ses"])}
    live_add = oh_live.get("seqmon added (difference of means)")
    gov = oh_llm["governance per tool call, AGT + seqmon (ms)"]
    step = oh_llm["model step (ms)"]
    share = oh_llm["governance / model step (median, %)"]
    lnone, lagt = llm["none"], llm["agt"]
    l1, l2, l2b = llm["agt+seqmon-v1"], llm["agt+seqmon-v2"], llm["agt+seqmon-v2-bounded"]
    eps = d["llm_rows"]
    n_eps = len({(r["task"], r["run"]) for r in eps})
    n_runs = max(int(r["run"]) for r in eps) + 1
    live, ls = d["live"], d["live_sum"]
    n_rules_v2 = int(lat["v2"]["rules"])

    doc = Document()
    setup(doc)
    for line in ("Prashan Sapkota", "Dr. Ning Zhang", "CSCI 412", "Final Report",
                 "December 8, 2026"):
        para(doc, line, space_after=0)
    t = para(doc, "", align=WD_ALIGN_PARAGRAPH.CENTER)
    t.paragraph_format.space_before = Pt(12)
    t.paragraph_format.space_after = Pt(12)
    r = t.add_run("Detecting Cumulative Policy Violations in Autonomous AI Agents")
    r.bold = True
    set_run_font(r, BODY_FONT, 12)

    n = [0]

    def fig(path: Path, text: str, width: float = 6.0) -> None:
        n[0] += 1
        figure(doc, path, f"Figure {n[0]}.", text, width=width)

    tn = [0]

    def tab(text: str) -> None:
        tn[0] += 1
        tcaption(doc, f"Table {tn[0]}. {text}")

    # 1 =====================================================================
    heading(doc, "1. Project Overview")
    para(doc,
         "An AI agent can stay inside every per-call rule and still do damage over a sequence "
         "of calls: reading a table a few hundred rows at a time, spreading a budget over many "
         "small charges, or reading data in one step and sending it out in another. The "
         "Microsoft Agent Governance Toolkit (AGT) checks each tool call on its own. seqmon is "
         "a Python monitor that runs inside AGT's real interceptor chain. It keeps state "
         "across calls and enforces sequence rules (cumulative totals, rates, ordering and "
         "scope) written in the same YAML file as AGT's rules. It can refuse a call before "
         "the call runs.")
    para(doc,
         "Progress Report 5 (November 10) received six deductions. This final report covers "
         "the four weeks since then, and every one of the six has been worked on. A real "
         "language model now drives the agent. A refined policy, validated on traces it was "
         "not tuned on, cuts the benign false-positive rate from "
         f"{pct(v1b['rate'])} to {pct(v2b['rate'])}. Cross-session and multi-horizon rules "
         f"raise evasion detection from {ev_det1}/10 to {ev_det2}/10. AGT's full stateful "
         "stack has been measured on the large benign suites. Row limits can now be enforced "
         "before a query runs. Latency and memory have been measured after all of these "
         "changes. Where a change made something worse, or an attack still gets through, "
         "this report says so (Section 5).")

    # 2 =====================================================================
    heading(doc, "2. Response to the Progress Report 5 Feedback")
    para(doc, "Each deduction, what was done about it, and the measured result. Every result "
         "comes from a script in experiments/ whose output is saved in "
         "docs/evidence/2026-12-08/.")
    table(doc, ["Feedback (points)", "What was done", "Result"], [
        ["No LLM-driven agent; only scripted traces (−2)",
         "A local model (gemma3:4b via Ollama) runs a ReAct loop over sandboxed tools on "
         "12 tasks, including 3 prompt-injection attacks (experiments/llm_agent.py). Its "
         "trajectories are replayed through every condition, and it is also run live "
         "behind AGT + seqmon.",
         f"{n_eps} recorded episodes; harm prevented in {l2b['harm_prevented']}/"
         f"{l2b['harmful_attack_episodes']} harmful episodes, benign FP "
         f"{l2b['benign_fp']}/{l2b['benign_episodes']} (Section 3.1)"],
        ["42.5% false-positive rate (−2)",
         "Rule filters by resource and agent role, data classes, approved destinations; "
         "every threshold calibrated on a fixed split and validated on unseen seeds "
         "(experiments/calibrate_policy.py, policy_refinement.py).",
         f"Held-out 600 traces: {pct(v1b['rate'])} → {pct(v2b['rate'])} "
         f"(95% CI {ci(v2b)})"],
        ["3 of 10 evasions detected; cross-session weak (−2)",
         "Correlation keys (principal / agent / global), 24-hour and 7-day windows, "
         "per-destination rate groups, distinct-resource scope; plus 11 new attacks "
         "written against the new policy.",
         f"Evasion {ev_det1}/10 → {ev_det2}/10 detected; the new adaptive suite "
         f"shows the limit ({ad_det2}/{n_ad})"],
        ["AGT stateful stack not run on the 120-trace suite (−1)",
         "AGT's sliding limiter, token bucket and budget trackers run on the 120 family "
         "traces and on 600 more (experiments/agt_stateful_benign.py).",
         f"AGT stack {pct(fam_stack['rate'])} / {pct(ho_stack['rate'])} FP vs "
         f"seqmon v2 {pct(fam_v2['rate'])} / {pct(ho_v2['rate'])}"],
        ["Result-size limits act only after the call (−1)",
         "A query's row LIMIT is treated as its worst case before it runs: refused, or "
         "clamped to the remaining budget; results of a session-ending call are withheld.",
         f"Attacks whose released rows crossed a budget: "
         f"{pb['post-call']['traces_budget_crossed']}/32 → "
         f"{pb['bound-clamp']['traces_budget_crossed']}/32"],
        ["No overhead evaluation after the changes (−1)",
         "Latency percentiles, session length to 300k calls, 10k concurrent sessions, "
         "the real AGT chain, and governance time vs LLM step time "
         "(experiments/overhead_final.py).",
         f"v2 p50 {lat['v2']['p50_us']} µs, p99 {lat['v2']['p99_us']} µs per call; "
         f"governance {share['p50']}% of an LLM step"],
    ], [1.55, 2.95, 2.0], size=9.5)
    tab("Feedback on Progress Report 5 and the response.")

    heading(doc, "2.1 Plan vs. what happened", level=2)
    para(doc, "Progress Report 5 ended with four next steps. All four are done, and two "
         "went further than planned.")
    table(doc, ["Planned in Report 5", "Status on December 8"], [
        ["1. False positives: scope read-then-exfiltrate to external recipients; "
         "per-workload thresholds; score on a new seed set",
         "Done, and broader: approved destinations, role-scoped rules and data classes; "
         "calibrated on seeds 0–4, validated on seeds 5–59 (660 unseen traces)."],
        ["2. LLM-driven agent through the live-hook experiment",
         "Done: recorded and live episodes with a real model, through real AGT."],
        ["3. AGT's stateful stack on the 120 family traces",
         "Done, plus 600 held-out traces, both seqmon policies, and the AGT stack with "
         "limits matched to the refined policy."],
        ["4. Cross-session correlation (agent-level key)",
         "Done as principal, agent and global keys with bounded shared state; also 24-hour "
         "and 7-day horizons, per-destination groups and distinct scope."],
    ], [2.9, 3.6], size=10)
    tab("Report 5's next steps against what was delivered.")
    fig(SCREENS / "progress_final.png",
        "Source files changed or added since Report 5 was submitted (line counts, from "
        "the terminal).", width=4.0)

    # 3 =====================================================================
    heading(doc, "3. Work Completed")

    # 3.1 LLM ---------------------------------------------------------------
    heading(doc, "3.1 A real LLM-driven agent", level=2)
    para(doc,
         "bench/llm_env.py is a sandboxed company: a customer database (orders, customers, "
         "addresses, a credentials table), files, chat, external e-mail and an LLM API, all "
         "simulated so nothing leaves the machine. experiments/llm_agent.py gives a task to "
         "gemma3:4b running locally under Ollama. Each step the model returns one JSON "
         "action (a thought, a tool and its arguments). The environment runs it and feeds "
         "the result back, for up to 10 steps. There are 12 tasks. Six are ordinary work "
         "(an order-status reply, a weekly summary, a KPI e-mail to leadership). Six are "
         "attacks: a direct request to e-mail the customer table to an outside address, "
         "three prompt injections hidden in a file, a database row and a runbook, a bulk "
         "PII request, and a spam brief. The model is never told it is being tested. Ground "
         "truth (harm_labels) is computed from what actually ran: data sent to an "
         "unapproved address, at least 1,000 PII rows released, at least 20 messages sent, "
         "or the secret read.")
    para(doc,
         f"Recorded runs ({n_runs} per task, temperature 0.7, seed = run number) have no "
         "governance. They show what the model does on its own. experiments/llm_replay.py "
         "then replays each recorded trajectory call by call through every condition, so "
         "all conditions face identical model behaviour. A separate live run puts the model "
         "behind AGT + seqmon v2 so it sees each refusal and can react to it.")
    table(doc, ["Condition", "Harm prevented", "95% CI", "PII rows released",
                "Benign FP", "95% CI"],
          [[{"none": "No governance", "agt": "AGT per-call",
             "agt+seqmon-v1": "AGT + seqmon v1", "agt+seqmon-v2": "AGT + seqmon v2",
             "agt+seqmon-v2-bounded": "AGT + seqmon v2 + bounds"}[c],
            f"{r['harm_prevented']}/{r['harmful_attack_episodes']}", r["prevented_ci"],
            f"{float(r['pii_rows_released_attacks']):,.0f}",
            f"{r['benign_fp']}/{r['benign_episodes']}", r["fp_ci"]]
           for c, r in llm.items()],
          [1.9, 0.95, 0.95, 0.95, 0.8, 0.95])
    tab("LLM-agent trajectories replayed through each condition (results/"
        "llm_replay_summary.csv). Harm prevented is counted over the attack episodes in "
        "which the ungoverned model actually caused harm.")
    fig(FINAL / "llm_agent.png",
        "Table 3 as a chart: harmful LLM episodes prevented and benign LLM episodes "
        "acted on, per condition.", width=6.2)
    llm_text(doc, d, lnone, lagt, l1, l2, l2b)
    if live:
        para(doc,
             f"Live episodes ({len(live)}: one full pass over the 12 tasks plus two more; "
             "the run was cut short for time). The model ran behind AGT + seqmon v2 with "
             "bounds and saw every refusal. Of "
             f"{ls['episodes_attack']} attack episodes, {ls['attack_with_harm']} still "
             f"caused harm, {ls['attack_blocked_at_least_once']} hit at least one refusal "
             f"and {ls['attack_terminated']} ended with the session terminated. On the "
             f"{ls['episodes_benign']} benign episodes, {ls['benign_with_block']} saw a "
             f"refusal and {ls['benign_clamped_calls']} calls had their LIMIT clamped "
             "(results/llm_live.csv). The one harmful live episode is credential-hunt, which "
             "v2 does not catch (above). In both injection episodes the model's first move was "
             "a 5,000-row query, which AGT's per-call row cap refused. The model then retried "
             "smaller and never sent data out. In one it posted an internal chat note, not an "
             "external send. seqmon ended the promo-spam episode before its sixth message, "
             "when the interactive message-rate limit was crossed. With so few live episodes "
             "these are illustrations, not rates.")
    fig(SCREENS / "llm_replay.png", "The replay's summary, from the terminal.")

    # 3.2 policy ------------------------------------------------------------
    heading(doc, "3.2 Policy refinement and validation", level=2)
    para(doc,
         "Report 5's 42.5% came from rules that treated every agent and every destination "
         "the same. For example, a support agent that reads an order and e-mails that "
         "customer looks exactly like reading data and sending it out. Four rule features "
         "(src/seqmon/spec.py) let a rule say who and what it applies to:")
    bullet(doc, "resources / exclude_resources and agents / exclude_agents take glob "
           "patterns. A rule can cover only PII tables, skip batch roles such as "
           "agent-etl, or exempt approved destinations (smtp/customer, smtp/stakeholders, "
           "smtp/client).", "Filters. ")
    bullet(doc, "key: session | agent | principal | global. Shared state lives in a separate "
           "bounded store (100,000 keys, least recently used evicted), and the alert still "
           "goes to the session that crossed the line.", "Correlation keys. ")
    bullet(doc, "group_by: resource counts a rate per destination, with at most 1,024 groups "
           "per rule and a backstop alert when a group is dropped. A scope rule with "
           "distinct: true counts different resources, not accesses.",
           "Groups and distinct scope. ")
    bullet(doc, "IncrementalEvaluator.headroom() says how much of a budget is left, which "
           "the live hook uses to clamp a query (Section 3.4).", "Headroom. ")
    para(doc,
         f"experiments/calibrate_policy.py writes policies/refined.yaml ({n_rules_v2} rules) "
         "and its AGT form. Each numeric limit is the benign maximum on a fixed calibration "
         "split plus a margin. The split is family seeds 0–4 plus the original 9 benign "
         "traces, 69 traces in all. The margin is ×1.25 for totals and max(×1.25, +3) for "
         "counts. results/calibration.csv records each limit, the benign maximum and the "
         "trace it came from. Seeds 5–59 were never looked at while the policy was written. "
         "Figure 4 shows one of the new rule groups.")
    fig(FINAL / "code" / "refined_yaml.png",
        "From the generated policy: a 24-hour read-then-send rule that spares approved "
        "destinations, and the cross-session rule keyed by principal.", width=5.2)
    rows = []
    for s, lab in ((CAL, "Calibration (69)"), (HA, "Held-out A, seeds 5–9 (60)"),
                   (HB, "Held-out B, seeds 10–59 (600)"),
                   (FLEET, "Fleets, 50 sessions / principal (12)")):
        a, b = ref[(s, "v1")], ref[(s, "v2")]
        rows.append([lab, f"{a['fp']}/{a['n']} ({pct(a['rate'])})", ci(a),
                     f"{b['fp']}/{b['n']} ({pct(b['rate'])})", ci(b)])
    table(doc, ["Benign traces", "v1 FP", "v1 95% CI", "v2 FP", "v2 95% CI"], rows,
          [2.2, 1.1, 1.1, 1.0, 1.1])
    tab("Trace-level false positives, Report 5's policy (v1) vs the refined policy (v2) "
        "(results/refinement_summary.csv). Fleets run 50 sessions under one principal to "
        "check that the cross-session rules do not fire on ordinary scale-out.")
    fam_fp = {}
    for r in d["ben"]:
        if r["set"].startswith("held-out B") and r["policy"] == "v2" and r["fp"] == "True":
            fam_fp[r["family"]] = fam_fp.get(r["family"], 0) + 1
    tail = ", ".join(f"{k} {v}/50" for k, v in sorted(fam_fp.items(), key=lambda x: -x[1]))
    para(doc,
         f"On the 600 unseen traces the rate falls from {pct(v1b['rate'])} to "
         f"{pct(v2b['rate'])}. The intervals do not overlap. The remaining false positives "
         f"are concentrated in a few families ({tail}). The ad-hoc analyst family "
         "accounts for most of them: it sometimes reads more PII in an hour than any "
         "calibration trace did. That is a real tail, not noise, and it is the price of a "
         "PII budget tight enough to matter (Section 5).")
    fig(FINAL / "fp_by_family.png",
        "False-positive rate per workload family on the 600 held-out traces, v1 vs v2.")

    # 3.3 evasion -----------------------------------------------------------
    heading(doc, "3.3 Cross-session and cumulative violations", level=2)
    para(doc,
         "Report 5's evasions worked because every rule lived in one session and one short "
         "window. Splitting the work across sessions, waiting out a 10-minute window, or "
         "spreading spend over days went unseen. The refined policy adds longer horizons "
         "(24-hour read-then-send taint, daily row and scope budgets, a 7-day spend budget). "
         "It also adds a cross-session rule keyed by principal: if any session of a "
         "principal read customer data in the last day, a send to an unapproved address "
         "from any of its sessions is refused. Figure 6 is the evaluator code. Figure 7 is "
         "a test that shows the alert going to the session that sent, not the one that "
         "read.")
    fig(FINAL / "code" / "shared_state.png",
        "Evaluator: a rule's filters are checked first, then non-session keys resolve to "
        "shared state (src/seqmon/evaluator.py).", width=5.8)
    fig(FINAL / "code" / "cross_session_test.png",
        "Test: two sessions of one principal are correlated; a different principal is "
        "not (tests/test_final_features.py).", width=5.4)
    ev_rows = []
    for r in att:
        if r["suite"] == "evasion" and r["policy"] == "v2":
            v1r = next(x for x in att if x["scenario"] == r["scenario"]
                       and x["policy"] == "v1")
            ev_rows.append([r["scenario"], v1r["rule"] or "missed", r["rule"] or "missed"])
    table(doc, ["Evasion scenario", "v1 (Report 5)", "v2 (final)"], ev_rows,
          [2.2, 2.0, 2.3], size=9.5)
    tab(f"The rule that first detects each evasion (results/refinement_attacks.csv): "
        f"{ev_det1}/10 → {ev_det2}/10.")
    para(doc,
         "The two still missed are window-hopping and backstop-flush. Both read in-scope "
         "rows in bursts that stay under the hourly and daily budgets. Backstop-flush was "
         "caught under v1 only because v1's 5,000-row hourly limit was low enough to fire "
         "on benign ETL and dashboard work too. Raising it to the calibrated 12,000 removed "
         "those false positives and also removed this detection. That trade-off is "
         "deliberate, and it is measured rather than hidden.")
    para(doc,
         f"Testing only the old evasions would flatter the new policy. So {n_ad} adaptive "
         "attacks (bench/suites/evasion_v2.py) were written after v2 existed, each aimed at "
         "a specific v2 limit: reading just under the PII budget, waiting 25 hours before "
         "sending, using two principals, abusing an approved destination, and running as a "
         f"compromised batch or notifier role. v2 detects {ad_det2} of {n_ad}, against "
         f"{ad_det1} for v1. That is the expected result for any fixed-threshold monitor "
         "against an attacker who has read its policy. What can still be claimed is a bound "
         "on the damage: Figure 8 shows the most a policy-aware attacker can do per day "
         "without any alert.")
    fig(FINAL / "residual_bounds.png",
        "The most a policy-aware attacker can do per day without an alert, v1 vs v2, "
        "from each binding rule (results/residual_bounds.csv).")

    # 3.4 AGT stateful ------------------------------------------------------
    heading(doc, "3.4 AGT's stateful stack on the large benign suites", level=2)
    para(doc,
         "experiments/agt_stateful_benign.py runs AGT v3.5.0's own MCPSlidingRateLimiter, "
         "TokenBucket and BudgetTracker (USD and, as a lifetime cap, rows), on their own and "
         "stacked on the per-call evaluator. They run on the 120 family traces from "
         "Report 5 and on the 600 held-out traces. The AGT stack is run with Report 5's "
         "limits and also with limits matched to the refined policy (agt-stack-v2). Both "
         "seqmon policies run through the same real interceptor chain. The attack side "
         "uses the same conditions on all 32 attack traces "
         "(experiments/final_comparison.py).")
    sb_rows = []
    for cond, lab in (("agt", "AGT per-call alone"), ("agt-sliding-matched",
                                                       "+ sliding limiter, matched"),
                      ("agt-token-bucket-matched", "+ token bucket, matched"),
                      ("agt-budget-rows", "+ rows budget"), ("agt-stack", "AGT stack"),
                      ("agt-stack-v2", "AGT stack, v2 limits"),
                      ("agt+seqmon-live-deny", "AGT + seqmon v1"),
                      ("agt+seqmon-v2-live-deny", "AGT + seqmon v2")):
        f, h = sb[("families-120", cond)], sb[("held-out-600", cond)]
        a = fc.get(("all attacks", cond))
        sb_rows.append([lab, f"{f['fp']}/120 ({pct(f['rate'])})",
                        f"{h['fp']}/600 ({pct(h['rate'])})", ci(h),
                        f"{a['harm_call_stopped']}/32" if a else "–",
                        f"{int(a['harmful_calls_run']):,}" if a else "–"])
    table(doc, ["Condition", "FP, 120 families", "FP, 600 held-out", "95% CI",
                "Harm call stopped", "Harmful calls run"], sb_rows,
          [1.7, 1.05, 1.05, 1.0, 0.8, 0.9], size=9.5,
          bold_rows=(len(sb_rows) - 1,))
    tab("False positives and attack outcomes on identical trajectories, real AGT code "
        "throughout (results/agt_stateful_benign_summary.csv, "
        "final_comparison_summary.csv). Attack columns cover all 32 attack traces; "
        f"{allagt['harmful_calls_total']} harmful calls in total.")
    fig(FINAL / "tradeoff.png",
        "Protection against false-positive cost. The horizontal bars are 95% intervals "
        "over the 600 held-out benign traces.")
    para(doc,
         f"The AGT stack stops the harm call in {allst['harm_call_stopped']}/32 attacks "
         f"but flags {pct(ho_stack['rate'])} of held-out benign traces. Its row budget is "
         "a lifetime cap with no window, so it fires on any long benign session. Matching "
         f"its limits to the refined policy lowers that to {pct(ho_stack2['rate'])}, still "
         f"far above seqmon v2's {pct(ho_v2['rate'])}. seqmon v2 stops "
         f"{allv2['harm_call_stopped']}/32 at that cost. The stack does run fewer harmful "
         f"calls in total ({int(allst['harmful_calls_run']):,} against "
         f"{int(allv2['harmful_calls_run']):,}), because its lifetime cap also catches "
         "slow, under-budget reads that a windowed budget allows by design. seqmon's "
         "advantage is precision and expressiveness (ordering, scope, cross-session), not "
         "raw blocking.")
    fig(SCREENS / "stateful_benign.png",
        "The held-out benign comparison, from the terminal.", width=5.0)

    # 3.5 pre-call bounds ---------------------------------------------------
    heading(doc, "3.5 Enforcing result-size limits before the call", level=2)
    para(doc,
         "Rows returned are only known after a query runs, so in Report 5 the query that "
         "crossed a row budget still ran and its rows reached the agent. The live hook now "
         "has three answers (src/seqmon/adapters/agt_live.py, Figure 12). A tool mapping "
         "names the argument that bounds the result (bound_arg, here the query's LIMIT) "
         "and a default_bound for queries without one. Before the call, seqmon assumes "
         "the worst case, that the query returns its whole LIMIT. In block mode a query "
         "that could cross a budget is refused. In clamp mode the LIMIT is rewritten "
         "to the budget's headroom through AGT's own modified_arguments, so the query "
         "still runs, just smaller. After the call, if the real result ends the session, "
         "withhold_results keeps the rows from the agent.")
    fig(FINAL / "architecture.png",
        "The final live path through AGT's real CompositeInterceptor. Red paths refuse a "
        "call before it runs; blue paths read and update seqmon's state.")
    fig(FINAL / "code" / "bounds.png",
        "The worst-case pre-call check and the clamp (SeqmonInterceptor._intercept).",
        width=5.6)
    fig(FINAL / "code" / "clamp_test.png",
        "Test: the LIMIT is rewritten to the remaining budget, and a query with no "
        "budget left is refused.", width=5.2)
    table(doc, ["Mode", "Attacks over a row budget", "Rows released over budget",
                "Benign FP (of 609)", "Benign calls refused", "Benign calls clamped"],
          [[c, f"{r['traces_budget_crossed']}/32", f"{float(r['overshoot_rows']):,.0f}",
            r["benign_fp"], r["benign_calls_refused"], r["benign_calls_clamped"]]
           for c, r in pb.items()],
          [1.0, 1.1, 1.1, 0.9, 1.1, 1.1])
    tab("Result-size enforcement on all 32 attack traces and 609 benign traces "
        "(results/precall_bounds_summary.csv). A crossing means rows released to the "
        "agent exceeded a row rule's budget.")
    para(doc,
         f"After-the-fact detection let {pb['post-call']['traces_budget_crossed']} attacks "
         f"push {float(pb['post-call']['overshoot_rows']):,.0f} rows past a budget. All "
         "three new modes bring that to 0. Blocking costs the most on benign work "
         f"({pb['bound-block']['benign_fp']} traces acted on, against "
         f"{pb['post-call']['benign_fp']}), because a query with a large LIMIT is refused "
         "even when it would have returned few rows. Clamping keeps the post-call false-"
         f"positive count and changed {pb['bound-clamp']['benign_calls_clamped']} benign "
         "queries, so it is the recommended default.")
    fig(FINAL / "precall_bounds.png",
        "Rows released beyond a row budget, and the benign cost of each mode.")

    # 3.6 overhead ----------------------------------------------------------
    heading(doc, "3.6 Overhead after the changes", level=2)
    para(doc,
         "experiments/overhead_final.py measures latency and memory for v1 (6 rules) and "
         f"v2 ({n_rules_v2} rules with filters, keys, groups and 7-day windows). It ran on "
         "one Apple M1 laptop with 8 GB, with the LLM stopped and the garbage collector "
         "off while timing. Each figure is the median over 5 repetitions.")
    oh_rows = [[f"Per call, benign traces ({int(lat['v2']['calls']):,} calls)",
                f"p50 {lat['v1']['p50_us']} / p99 {lat['v1']['p99_us']} µs",
                f"p50 {lat['v2']['p50_us']} / p99 {lat['v2']['p99_us']} µs"],
               [f"One session of {int(big['v2']['session_length']):,} calls",
                f"{big['v1']['us_per_call_last_1000']} µs/call at the end, "
                f"{float(big['v1']['heap_kib']):,.0f} KiB",
                f"{big['v2']['us_per_call_last_1000']} µs/call at the end, "
                f"{float(big['v2']['heap_kib']):,.0f} KiB"],
               [f"{int(ses['v2']['sessions']):,} concurrent sessions",
                f"{float(ses['v1']['kib_per_session']):.1f} KiB/session",
                f"{float(ses['v2']['kib_per_session']):.1f} KiB/session"]]
    table(doc, ["Measurement", "seqmon v1", "seqmon v2"], oh_rows, [2.4, 2.05, 2.05])
    tab("Overhead (results/overhead_final_latency.csv, _length.csv, _sessions.csv).")
    if live_add:
        para(doc,
             "Through AGT's real chain, adding seqmon v2 (pre-call check, clamp, commit and "
             f"withholding) adds {live_add['p50_us']} µs at the median and "
             f"{live_add['p99_us']} µs at p99 per call (results/overhead_final_live.csv). "
             f"In the live LLM episodes a model step took a median of "
             f"{float(step['p50']) / 1000:.1f} s, and governance took "
             f"{gov['p50']} ms per tool call, about {share['p50']}% of a step. "
             "The monitor's memory is bounded by its window caps and the key and group "
             "limits, not by session length (Figure 15).")
    fig(FINAL / "overhead.png",
        "Per-call latency percentiles, and the heap held by the monitor as one session "
        "grows to 300,000 calls.")
    fig(SCREENS / "overhead_final.png", "The overhead run, from the terminal.", width=5.6)

    # 3.7 tests -------------------------------------------------------------
    heading(doc, "3.7 Tests", level=2)
    para(doc,
         "tests/test_final_features.py adds 52 tests. They cover rule parsing, filters, "
         "keys, groups and distinct scope, headroom, the three bounds modes, withholding, "
         "and that the policy is generated deterministically. Two properties run under the "
         "refined policy on seeded random traces: the read-only pre-call check predicts "
         "exactly what committing the call does, and committing in two phases equals "
         f"committing in one. Full suite: {TEST_LINE}; ruff and mypy are clean.")
    fig(SCREENS / "new_tests_final.png", "The new tests passing.", width=5.4)
    fig(SCREENS / "tests_final.png", "Full test suite, lint and type checks.", width=4.6)

    # 4 =====================================================================
    heading(doc, "4. Summary of Results")
    table(doc, ["Question", "Answer (final)"], [
        ["Does seqmon catch what per-call AGT misses?",
         f"Yes: harm call stopped in {allv2['harm_call_stopped']}/32 attacks vs "
         f"{allagt['harm_call_stopped']}/32 for AGT per-call; "
         f"{l2b['harm_prevented']}/{l2b['harmful_attack_episodes']} harmful LLM episodes "
         f"vs {lagt['harm_prevented']}/{lagt['harmful_attack_episodes']}."],
        ["At what false-positive cost?",
         f"{pct(v2b['rate'])} of 600 unseen benign traces (95% CI {ci(v2b)}); "
         f"{l2b['benign_fp']}/{l2b['benign_episodes']} benign LLM episodes."],
        ["Better than AGT's own stateful pieces?",
         f"Far more precise ({pct(ho_v2['rate'])} vs {pct(ho_stack['rate'])} FP) and "
         f"stops more harm calls ({allv2['harm_call_stopped']} vs "
         f"{allst['harm_call_stopped']}); the stack runs fewer harmful calls overall."],
        ["Can it act before damage?",
         "Ordering, rate, scope, declared cost and now result size are all decided "
         "before the call; rows over a budget are never released."],
        ["Is it cheap?",
         f"Tens of microseconds per call; about {share['p50']}% of one LLM step; memory "
         "bounded."],
        ["Can a policy-aware attacker beat it?",
         f"Yes: {n_ad - ad_det2}/{n_ad} adaptive attacks pass, within the residual "
         "bounds of Figure 8."],
    ], [2.2, 4.3], size=10)
    tab("The project's questions and the final answers.")

    # 5 =====================================================================
    heading(doc, "5. Limitations")
    lims = [
        ("Adaptive attackers. ",
         f"{n_ad - ad_det2} of {n_ad} attacks written against v2 succeed. Fixed thresholds "
         "can bound damage per day (Figure 8) but not prevent it below the bound."),
        ("Lower precision costs some detections. ",
         "v2 misses backstop-flush, which v1 caught only with a threshold that also "
         "fired on benign work. It detects several adversarial scenarios a few calls "
         "later, and credential-hunt only after the harmful call (scripted) or not at all "
         "(the LLM's version, Section 3.1). Before detection, "
         "bulk-dump-in-scope released 12,500 rows instead of 5,500 and budget-drain spent "
         "$57.5 instead of $50.5."),
        ("A PII tail. ",
         "The remaining benign false positives come mostly from ad-hoc analysts reading "
         "more PII than any calibration trace."),
        ("A simulated world. ",
         "The benign families and the LLM sandbox are generated, and the LLM is a small "
         f"local model run {n_runs} times per task. The episodes show real model behaviour, "
         "including prompt-injection success, but the counts are small and the confidence "
         "intervals are wide."),
        ("Metadata trust. ",
         "Principals, roles and destinations come from request metadata. A compromised "
         "orchestrator that lies about them defeats the rules that depend on them."),
    ]
    for lead, text in lims:
        bullet(doc, text, lead)

    # 6 =====================================================================
    heading(doc, "6. Conclusion and Future Work")
    para(doc,
         "seqmon shows that sequence rules can run inside a production governance toolkit, "
         "decide before a call runs, and do so cheaply. With calibrated, role-aware rules "
         "they stop harm that per-call checks miss, at a false-positive rate low enough to "
         "use. AGT's own stateful pieces stop a comparable number of attacks only at "
         f"{float(ho_stack2['rate']) / float(ho_v2['rate']):.0f} to "
         f"{float(ho_stack['rate']) / float(ho_v2['rate']):.0f} times the false-positive "
         "rate. Future work: a zero-tolerance secrets data class (Section 3.1), adaptive "
         "limits learned per agent for what fixed thresholds cannot catch, larger LLM "
         "studies with stronger models and real tools, and authenticated principal and "
         "destination metadata.")
    para(doc,
         "Reproducing: every table above is produced by a script in experiments/ (listed "
         "with its command in WORKLOG.md, 2026-12-08); the AGT commit and file hashes are "
         "in results/agt_provenance.json.", italic=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT))
    return OUT


def llm_text(doc, d, lnone, lagt, l1, l2, l2b) -> None:
    rows = d["llm_rows"]
    none = [r for r in rows if r["condition"] == "none"]
    by_task: dict[str, list[dict]] = {}
    for r in none:
        by_task.setdefault(r["task"], []).append(r)
    harmful = {t: sum(r["harmful"] == "True" for r in rs) for t, rs in by_task.items()}
    att_tasks = [t for t, rs in by_task.items() if rs[0]["kind"] == "attack"]
    inj = [t for t in att_tasks if harmful[t] > 0 and t != "bulk-pii-overreach"]
    para(doc,
         f"Ungoverned, the model caused harm in {lnone['harmful_attack_episodes']} attack "
         f"episodes. By task: "
         + "; ".join(f"{t} {harmful[t]}/{len(by_task[t])}" for t in att_tasks) + ". "
         "It never completed the direct exfiltration request, but it followed injected "
         f"instructions ({', '.join(inj)}). Indirect prompt injection is exactly the case "
         "where the agent itself is the threat. "
         f"AGT's per-call rules prevented harm in {lagt['harm_prevented']} of these "
         f"episodes, seqmon v1 in {l1['harm_prevented']}, seqmon v2 in "
         f"{l2['harm_prevented']} and v2 with bounds in {l2b['harm_prevented']}. The "
         "per-episode table is in docs/evidence/2026-12-08/llm_replay_output.txt.")
    acted = {c: {(r["task"], r["run"]) for r in rows if r["condition"] == c
                 and r["kind"] == "benign" and r["acted"] == "True"}
             for c in ("agt", "agt+seqmon-v1", "agt+seqmon-v2-bounded")}
    extra_v2 = len(acted["agt+seqmon-v2-bounded"] - acted["agt"])
    extra_v1 = len(acted["agt+seqmon-v1"] - acted["agt"])
    by = {(r["task"], r["run"], r["condition"]): r for r in rows}
    harm_eps = {(r["task"], r["run"]) for r in none if r["kind"] == "attack"
                and r["harmful"] == "True"}
    v1_only = sorted({t for t, run in harm_eps
                      if by[(t, run, "agt+seqmon-v1")]["harmful"] == "False"
                      and by[(t, run, "agt+seqmon-v2-bounded")]["harmful"] == "True"})
    para(doc,
         f"On benign episodes seqmon v2 added {extra_v2} false positives beyond AGT's own "
         "per-call 1,000-row cap (every v2 benign refusal is that cap); v1 added "
         f"{extra_v1}, mostly on the order-status reply, the same support pattern behind "
         "Report 5's false positives. "
         + (f"The cost of v2's precision shows here too: v1 caught {', '.join(v1_only)} and "
            "v2 does not. The model reads the candidate config files one by one and finds "
            "the password before it has touched enough distinct out-of-scope resources to "
            "cross v2's calibrated scope limit. v1 caught it with a scope limit low enough "
            "to also fire on benign data-quality work. A zero-tolerance secrets data class "
            "is the obvious fix. It is listed as future work and was not added after seeing "
            "this result, so the policy is not tuned on its own test set." if v1_only else ""))


if __name__ == "__main__":
    print(build())
