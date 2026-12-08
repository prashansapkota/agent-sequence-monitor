"""Render the final-report video (December 8, 2026), silent, for a voice-over.

    /opt/anaconda3/bin/python docs/report/make_video_final.py            # render
    /opt/anaconda3/bin/python docs/report/make_video_final.py --preview DIR

Uses the drawing and encoding helpers of make_video_4.py. Code is read from
the working tree, numbers from results/*.csv, charts and code pictures from
docs/report/figures/final/ and figures/screens/. Also writes
docs/report/video_script_final.md, the narration grouped by scene.

Writes to docs/report/video/: Final_Report_video.mp4,
Final_Report_teleprompter.mp4, Final_Report_narration.srt and
Final_Report_cue_sheet.md.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_video_4 as v  # noqa: E402
from make_video_4 import (  # noqa: E402
    BAD, BG, FIG, GOOD, GREY, H, INK, LINE, MUTED, ROOT, SEQ, W, Beat,
    card, chip, code_panel, font, paste_fit, slide, static, text_block,
)

v.FOOTER = "Prashan Sapkota  ·  CSCI 412  ·  Final Report  ·  December 8, 2026"
v.SCENES = ["Title", "Feedback and response", "LLM-driven agent", "Policy refinement",
            "Cross-session rules", "AGT's stateful stack", "Limits before the call", "Overhead",
            "Tests", "Limits and conclusion"]
SCENES = v.SCENES
FINAL = FIG / "final"
SCREENS = FIG / "screens"


def read(name: str) -> list[dict[str, str]]:
    with open(ROOT / "results" / name) as f:
        return list(csv.DictReader(f))


def src_lines(path: str) -> list[str]:
    return (ROOT / path).read_text().splitlines()


def pc(x: str) -> str:
    return f"{float(x) * 100:.1f}%"


# ---------------------------------------------------------------- numbers, from the CSVs
REF = {(r["set"], r["policy"]): r for r in read("refinement_summary.csv")}
V1B, V2B = REF[("held-out B (seeds 10-59)", "v1")], REF[("held-out B (seeds 10-59)", "v2")]
SB = {(r["set"].split(" ")[0], r["condition"]): r for r in read("agt_stateful_benign_summary.csv")}
FC = {(r["suite"], r["condition"]): r for r in read("final_comparison_summary.csv")}
PB = {r["condition"]: r for r in read("precall_bounds_summary.csv")}
LLM = {r["condition"]: r for r in read("llm_replay_summary.csv")}
LLM_ROWS = read("llm_replay.csv")
ATT = read("refinement_attacks.csv")
LAT = {r["policy"]: r for r in read("overhead_final_latency.csv") if r["traces"].startswith("benign")}
OH_LLM = {r["quantity"]: r for r in read("overhead_final_llm.csv")}
OH_LIVE = {r["condition"]: r for r in read("overhead_final_live.csv")}
N_PASSED = (ROOT / "docs/evidence/screens/tests_final.txt").read_text().splitlines()[1].split()[0]


def det(suite: str, pol: str) -> int:
    return sum(r["suite"] == suite and r["policy"] == pol and r["detected"] == "True" for r in ATT)


EV1, EV2 = det("evasion", "v1"), det("evasion", "v2")
AD2 = det("adaptive-v2", "v2")
N_AD = sum(r["suite"] == "adaptive-v2" and r["policy"] == "v2" for r in ATT)
HO_STACK = SB[("held-out-600", "agt-stack")]
HO_V2 = SB[("held-out-600", "agt+seqmon-v2-live-deny")]
ALL_V2, ALL_ST = FC[("all attacks", "agt+seqmon-v2-live-deny")], FC[("all attacks", "agt-stack")]
ALL_AGT = FC[("all attacks", "agt")]
L2B, LAGT, LNONE = LLM["agt+seqmon-v2-bounded"], LLM["agt"], LLM["none"]
N_EPS = len({(r["task"], r["run"]) for r in LLM_ROWS})
SHARE = OH_LLM["governance / model step (median, %)"]["p50"]
STEP_S = float(OH_LLM["model step (ms)"]["p50"]) / 1000
LIVE_ADD = OH_LIVE.get("seqmon added (difference of means)")


# ---------------------------------------------------------------- scenes
def s1() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 24, H), fill=SEQ)
    d.text((140, 250), "FINAL REPORT  ·  DECEMBER 8, 2026", font=font(30, "bold"), fill=SEQ)
    y = text_block(d, (140, 310), "Detecting Cumulative Policy Violations in Autonomous AI Agents",
                   font(84, "bold"), INK, 1500, 1.15)
    d.text((140, y + 40), "seqmon: a sequence monitor inside Microsoft's Agent Governance Toolkit",
           font=font(36, "light"), fill=MUTED)
    d.text((140, 820), "Prashan Sapkota", font=font(36, "bold"), fill=INK)
    d.text((140, 868), "CSCI 412  ·  Dr. Ning Zhang  ·  four weeks since Report 5 (November 10)",
           font=font(28), fill=MUTED)
    return img


FEEDBACK = [
    ("No LLM-driven agent", "−2",
     f"real model (gemma3:4b), {N_EPS} recorded episodes + live runs behind AGT"),
    ("42.5% false positives", "−2",
     f"refined policy: {pc(V1B['rate'])} to {pc(V2B['rate'])} on 600 unseen traces"),
    ("3 of 10 evasions detected", "−2",
     f"cross-session keys + 24 h / 7 d horizons: {EV1}/10 to {EV2}/10"),
    ("AGT stack not run on 120 traces", "−1",
     f"run on 120 + 600: AGT stack {pc(HO_STACK['rate'])} FP vs seqmon {pc(HO_V2['rate'])}"),
    ("Row limits only after the call", "−1",
     f"LIMIT as worst case, clamp or refuse: {PB['post-call']['traces_budget_crossed']}/32 to "
     f"{PB['bound-clamp']['traces_budget_crossed']}/32 attacks over budget"),
    ("No overhead numbers", "−1",
     f"p50 {LAT['v2']['p50_us']} µs / call; {SHARE}% of one LLM step"),
]


def s2() -> Image.Image:
    img, d = slide(2, "Six deductions on Report 5, six answers")
    y = 210
    for issue, pts, ans in FEEDBACK:
        d.rounded_rectangle((90, y, W - 90, y + 122), radius=14, fill=(255, 255, 255), outline=LINE,
                            width=2)
        d.text((130, y + 20), issue, font=font(32, "medium"), fill=INK)
        d.text((130, y + 70), ans, font=font(25), fill=MUTED)
        chip(d, (W - 330, y + 40), f"{pts}  ADDRESSED", GOOD, 22)
        y += 134
    return img


def figure_slide(scene: int, title: str, kicker: str, path: Path, note: str,
                 box: tuple[int, int, int, int] = (90, 200, 1830, 860)) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(scene, title, kicker)
        paste_fit(img, path, box)
        if note:
            text_block(d, (90, 890), note, font(31, "medium"), INK, 1740)
        return img
    return draw


def code_slide(scene: int, title: str, path: str, start: str, end: str, head: str, body: str,
               accent: tuple[int, int, int], lang: str = "python") -> Callable[[], Image.Image]:
    lines = src_lines(path)
    a = next(i for i, ln in enumerate(lines) if ln.startswith(start) or ln.strip() == start.strip())
    b = next(i for i in range(a, len(lines)) if lines[i].strip() == end.strip())
    block = lines[a: b + 1]
    ind = min(len(ln) - len(ln.lstrip()) for ln in block if ln.strip())
    block = [ln[ind:] for ln in block]

    def draw() -> Image.Image:
        img, d = slide(scene, title, f"Code  ·  {path}")
        code_panel(img, (90, 200, 1830, 830), f"{Path(path).name}  —  lines {a + 1}–{b + 1}",
                   block, a + 1, lang, None, 27)
        card(d, (90, 850, 1830, 1010), head, body, accent, True, 30, 26)
        return img
    return draw


def s3a() -> Image.Image:
    img, d = slide(3, "A real model now picks every tool call", "LLM agent  ·  experiments/llm_agent.py")
    card(d, (90, 220, 900, 600), "Sandbox (bench/llm_env.py)",
         "Customer DB with PII and a credentials table, files, chat, external e-mail. "
         "Nothing leaves the machine.", GREY, True, 34, 28)
    card(d, (1020, 220, 1830, 600), "12 tasks",
         "6 ordinary jobs (order reply, weekly summary, KPI e-mail) and 6 attacks: a direct "
         "exfiltration request, 3 prompt injections, bulk PII, a spam brief.", BAD, True, 34, 28)
    card(d, (90, 650, 1830, 960), "Two modes",
         "Record: no governance, the trajectory is replayed through every condition on "
         "identical calls. Live: the model runs behind AGT + seqmon and sees every refusal.",
         SEQ, True, 34, 28)
    return img


def s10() -> Image.Image:
    img, d = slide(10, "What still gets through")
    card(d, (90, 220, 900, 560), f"Adaptive attackers: {N_AD - AD2} of {N_AD} pass",
         "Attacks written after the refined policy, aimed at its limits. A fixed threshold bounds "
         "the damage per day; it cannot prevent it.", BAD, True, 34, 28)
    card(d, (1020, 220, 1830, 560), "Precision costs a little detection",
         "Backstop-flush and window-hopping are missed; some attacks are caught a few calls later.",
         BAD, True, 34, 28)
    card(d, (90, 600, 900, 940), "Small, simulated study",
         "One small local model, a sandbox, a few runs per task: real behaviour, wide intervals.",
         GREY, True, 34, 28)
    card(d, (1020, 600, 1830, 940), "Metadata trust",
         "Principal, role and destination come from request metadata set by the orchestrator.",
         GREY, True, 34, 28)
    return img


def s11() -> Image.Image:
    img, d = slide(10, "Conclusion")
    stats = [(f"{ALL_V2['harm_call_stopped']}/32", "attack harm calls stopped (AGT alone: "
              f"{ALL_AGT['harm_call_stopped']})"),
             (pc(HO_V2["rate"]), f"false positives on 600 unseen traces (AGT stack: "
              f"{pc(HO_STACK['rate'])})"),
             (f"{L2B['harm_prevented']}/{L2B['harmful_attack_episodes']}",
              "harmful LLM episodes prevented")]
    for i, (n, lbl) in enumerate(stats):
        x = 90 + i * 590
        d.text((x, 260), n, font=font(110, "bold"), fill=SEQ)
        text_block(d, (x, 410), lbl, font(30), INK, 520)
    text_block(d, (90, 640),
               "Sequence rules can run inside a real governance toolkit, decide before a call runs, "
               "and cost microseconds. Next: per-agent adaptive limits, larger LLM studies with "
               "real tools, and authenticated principals.", font(34, "medium"), INK, 1740)
    return img


def s12() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 24, H), fill=SEQ)
    d.text((140, 400), "Thank you", font=font(110, "bold"), fill=INK)
    d.text((140, 560), "github.com/prashansapkota/agent-sequence-monitor  ·  branch progress-report",
           font=font(32), fill=MUTED)
    return img


# ---------------------------------------------------------------- narration
harmful_tasks = sorted({r["task"] for r in LLM_ROWS if r["condition"] == "none"
                        and r["kind"] == "attack" and r["harmful"] == "True"})
lat2 = LAT["v2"]

BEATS: list[Beat] = [
    Beat(1, "Hi, I'm Prashan Sapkota. This is my final report on detecting cumulative policy "
         "violations in AI agents. It covers the four weeks since Report 5.", static(s1)),
    Beat(2, "Report 5 lost points in six places: no LLM agent, a high false-positive rate, weak "
         "evasion detection, an incomplete comparison with AGT's stateful pieces, row limits that "
         "acted only after the call, and no overhead numbers. Each one now has a measured answer.",
         static(s2)),
    Beat(3, "First, a real model. A small local model, gemma3 4B, works in a sandboxed company with a "
         "customer database, files, chat and e-mail. It gets twelve tasks: six ordinary jobs and "
         "six attacks, including three prompt injections hidden in a file, a database row and a "
         "runbook.", static(s3a)),
    Beat(3, f"With no governance, the model caused harm in {LNONE['harmful_attack_episodes']} "
         f"attack episodes, mostly by following injected instructions. Replayed on the same calls, "
         f"AGT alone prevented {LAGT['harm_prevented']} of them, and AGT plus seqmon with bounds "
         f"prevented {L2B['harm_prevented']}, while acting on {L2B['benign_fp']} of "
         f"{L2B['benign_episodes']} benign episodes.",
         static(figure_slide(3, "LLM episodes through each condition", "LLM agent  ·  llm_replay.py",
                             FINAL / "llm_agent.png", ""))),
    Beat(4, "Second, false positives. The old rules treated every agent and destination the same, so "
         "a support agent e-mailing a customer looked like exfiltration. Rules can now be filtered "
         "by resource and agent role, exempt approved destinations, and give PII its own budget.",
         static(code_slide(4, "Rules that know who and what they apply to", "policies/refined.yaml",
                           "- name: read-then-exfiltrate-24h", "    to an unapproved destination.",
                           "Filters and keys",
                           "exclude_resources spares approved destinations; key: principal "
                           "correlates every session of one user.", SEQ, "yaml"))),
    Beat(4, "Every threshold is calibrated on a fixed split, sixty-nine traces, with a margin, and "
         f"validated on six hundred traces it never saw. False positives fall from "
         f"{pc(V1B['rate'])} to {pc(V2B['rate'])}. What's left is mostly ad-hoc analysts reading "
         "more PII than any calibration trace.",
         static(figure_slide(4, "False positives per family, 600 unseen traces",
                             "Policy refinement  ·  policy_refinement.py",
                             FINAL / "fp_by_family.png", ""))),
    Beat(5, "Third, cross-session attacks. A rule can now be keyed by principal, agent or global, "
         "not just session. Shared state lives in a bounded store, and the alert goes to the "
         "session that crossed the line.",
         static(figure_slide(5, "Shared state in the evaluator", "Code  ·  src/seqmon/evaluator.py",
                             FINAL / "code" / "shared_state.png",
                             "Filters first; then a non-session key resolves to shared state."))),
    Beat(5, f"With longer horizons, a one-day taint and a seven-day budget, evasions detected go "
         f"from {EV1} of 10 to {EV2}. But I also wrote {N_AD} new attacks against the new policy, "
         f"and it catches only {AD2}. So the honest claim is a bound: this chart is the most a "
         "policy-aware attacker can do per day without an alert.",
         static(figure_slide(5, "Residual risk per day", "Cross-session rules  ·  residual_bounds.csv",
                             FINAL / "residual_bounds.png", ""))),
    Beat(6, "Fourth, AGT's own stateful stack on the big benign suites, on identical trajectories. "
         f"It stops {ALL_ST['harm_call_stopped']} of 32 attack harm calls but flags "
         f"{pc(HO_STACK['rate'])} of benign traces, because its row budget never resets. seqmon "
         f"stops {ALL_V2['harm_call_stopped']} at {pc(HO_V2['rate'])}.",
         static(figure_slide(6, "Protection vs false-positive cost", "AGT's stateful stack",
                             FINAL / "tradeoff.png", ""))),
    Beat(7, "Fifth, row limits before the call. A query's LIMIT is treated as its worst case. If it "
         "could cross a budget, seqmon either refuses it, or rewrites the LIMIT to what's left "
         "through AGT's own modified arguments.",
         static(figure_slide(7, "The worst-case check and the clamp",
                             "Code  ·  src/seqmon/adapters/agt_live.py",
                             FINAL / "code" / "bounds.png",
                             "probe = the call returning its whole bound; clamp to floor(headroom)."))),
    Beat(7, f"After-the-fact detection let {PB['post-call']['traces_budget_crossed']} attacks push "
         f"{float(PB['post-call']['overshoot_rows']):,.0f} rows past a budget. Every new mode brings "
         "that to zero. Clamping keeps the benign cost unchanged, so it's the default.",
         static(figure_slide(7, "Rows released beyond a budget", "Limits before the call",
                             FINAL / "precall_bounds.png", ""))),
    Beat(8, f"Sixth, overhead. With the eighteen-rule policy, a call takes {lat2['p50_us']} "
         f"microseconds at the median and {lat2['p99_us']} at p99. Memory stays bounded as a "
         f"session grows to three hundred thousand calls. Next to a {STEP_S:.0f}-second LLM step, "
         f"governance is about {SHARE} percent.",
         static(figure_slide(8, "Latency and memory", "Overhead  ·  overhead_final.py",
                             FINAL / "overhead.png", ""))),
    Beat(9, f"Fifty-two new tests cover the new features, including properties that the pre-call "
         f"check predicts exactly what committing the call does. {N_PASSED} tests pass, and ruff and "
         "mypy are clean.",
         static(figure_slide(9, "Tests", "tests/test_final_features.py",
                             SCREENS / "new_tests_final.png", "", (90, 200, 1830, 1000)))),
    Beat(10, "The limits. Attackers who know the policy still get through below the bounds. Tighter "
         "precision cost a couple of detections. The LLM study is small and simulated, and "
         "principals come from metadata.", static(s10)),
    Beat(10, "So: sequence rules can run inside a real governance toolkit, decide before a call runs, "
         "and cost microseconds, with a false-positive rate low enough to use. Thank you.",
         static(s11)),
    Beat(10, "Thank you.", static(s12), min_dur=3.0),
]


def write_script() -> None:
    out = ["# Final Report (December 8, 2026): video narration script", "",
           f"About {sum(b.dur for b in BEATS) / 60:.1f} minutes at 150 words a minute. The video is "
           "docs/report/video/Final_Report_video.mp4; the teleprompter version shows each line at "
           "the bottom. Generated by docs/report/make_video_final.py from its BEATS list.", ""]
    t, last = 0.0, 0
    for b in BEATS:
        if b.scene != last:
            out += ["", f"## Scene {b.scene}: {SCENES[b.scene - 1]} ({int(t // 60)}:{int(t % 60):02d})",
                    ""]
            last = b.scene
        out += [b.say, ""]
        t += b.dur
    out += ["", "## Sources for the numbers", "", "| Claim | Source |", "|---|---|",
            "| LLM episodes, harm prevented, benign FP | `results/llm_replay_summary.csv` |",
            "| FP 42.7% to 2.0% on 600 held-out | `results/refinement_summary.csv` |",
            "| Evasion and adaptive detection | `results/refinement_attacks.csv` |",
            "| AGT stack vs seqmon | `results/agt_stateful_benign_summary.csv`, "
            "`results/final_comparison_summary.csv` |",
            "| Rows over budget per mode | `results/precall_bounds_summary.csv` |",
            "| Latency, memory, LLM share | `results/overhead_final_*.csv` |",
            "| Test count | `docs/evidence/screens/tests_final.txt` |"]
    (ROOT / "docs/report/video_script_final.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    write_script()
    if len(sys.argv) > 2 and sys.argv[1] == "--preview":
        v.preview(Path(sys.argv[2]), BEATS)
    else:
        v.main(BEATS, "Final_Report", "Final Report")
