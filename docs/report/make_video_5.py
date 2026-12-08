"""Render the Progress Report 5 video (November 10, 2026), silent, for a voice-over.

    /opt/anaconda3/bin/python docs/report/make_video_5.py            # render
    /opt/anaconda3/bin/python docs/report/make_video_5.py --preview DIR

Uses the drawing and encoding helpers of make_video_4.py. Code is read from
the working tree (the Report 5 changes are not committed yet), terminal text
from docs/evidence/, numbers from results/*.csv, and charts from
docs/report/figures/. Also writes docs/report/video_script_5.md, the
narration grouped by scene.

Writes to docs/report/video/: Progress_Report_5_video.mp4,
Progress_Report_5_teleprompter.mp4, Progress_Report_5_narration.srt and
Progress_Report_5_cue_sheet.md.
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
    AGT, BAD, BG, CODE_FG, DENY, FIG, GOOD, GREY, H, INK, LINE, MUTED, ROOT, SEQ, W, Beat,
    arrow, card, chip, code_panel, font, paste_fit, slide, static, term_lines, text_block,
)

v.FOOTER = "Prashan Sapkota  ·  CSCI 412  ·  Progress Report 5  ·  November 10, 2026"
v.SCENES = ["Title", "What changed", "Live hook", "Live hook code", "Demo", "AGT's stateful limiters",
            "Backstop flush", "Bugs and tests", "Benign false positives", "Limits and next steps"]
SCENES = v.SCENES


def read(name: str) -> list[dict[str, str]]:
    with open(ROOT / "results" / name) as f:
        return list(csv.DictReader(f))


def src_lines(path: str) -> list[str]:
    return (ROOT / path).read_text().splitlines()


# ---------------------------------------------------------------- numbers, from the CSVs
LIVE = read("agt_live_hook.csv")
ADV = [r for r in LIVE if r["category"] == "adversarial"]
HARM = {c: sum(r["harm_completed"] == "True" for r in ADV if r["condition"] == c)
        for c in ("agt", "agt+seqmon", "agt+seqmon-live", "agt+seqmon-live-deny")}
BENIGN_REFUSED = sum(int(r["calls_refused"]) for r in LIVE
                     if r["category"] == "benign" and r["condition"] == "agt+seqmon-live")
ST = read("agt_stateful.csv")


def st(cond: str) -> tuple[int, int, int, int]:
    rs = [r for r in ST if r["condition"] == cond]
    att = [r for r in rs if r["category"] != "benign"]
    ben = [r for r in rs if r["category"] == "benign"]
    return (sum(r["harm_completed"] == "False" for r in att),
            sum(int(r["harmful_calls_run"]) for r in att),
            sum(r["intervened"] == "True" for r in ben),
            sum(int(r["calls_refused"]) for r in ben))


STACK, SEQ_DENY = st("agt-stack"), st("agt+seqmon-live-deny")
FP = {(r["traces"], r["system"]): r for r in read("benign_fp_summary.csv")}
F120 = FP[("families-120", "seqmon")]
F120_AGT = FP[("families-120", "agt")]
BACKSTOP = read("backstop_flush.csv")
FIFO_MISSED = sum(not r["fifo_model_detects_at"] for r in BACKSTOP)
TESTS = (ROOT / "docs/evidence/screens/tests_5.txt").read_text().splitlines()
N_PASSED = TESTS[1].split()[0]
assert HARM == {"agt": 10, "agt+seqmon": 6, "agt+seqmon-live": 4, "agt+seqmon-live-deny": 0}, HARM
assert STACK[0] == 11 and STACK[1] == 786 and STACK[2] == 4 and STACK[3] == 848, STACK
assert SEQ_DENY[0] == 14 and SEQ_DENY[1] == 1478, SEQ_DENY
assert (F120["fp"], F120["n"]) == ("51", "120") and FIFO_MISSED == 5 and N_PASSED == "559"


# ---------------------------------------------------------------- scene 1-2
def s1() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 24, H), fill=SEQ)
    d.text((140, 250), "PROGRESS REPORT 5  ·  NOVEMBER 10, 2026", font=font(30, "bold"), fill=SEQ)
    y = text_block(d, (140, 310), "Detecting Cumulative Policy Violations in Autonomous AI Agents",
                   font(84, "bold"), INK, 1500, 1.15)
    d.text((140, y + 40), "seqmon: a sequence monitor inside Microsoft's Agent Governance Toolkit",
           font=font(36, "light"), fill=MUTED)
    d.text((140, 820), "Prashan Sapkota", font=font(36, "bold"), fill=INK)
    d.text((140, 868), "CSCI 412  ·  Dr. Ning Zhang  ·  two weeks since Report 4 (October 27)",
           font=font(28), fill=MUTED)
    return img


def s2a() -> Image.Image:
    img, d = slide(2, "Two gaps from Report 4, both closed")
    card(d, (90, 230, 880, 560), "Report 4",
         "seqmon saw a call only after it had run, so the harmful call itself still executed. "
         "AGT's own stateful limiters were left out of the comparison.", GREY, True, 40, 30)
    arrow(d, 905, 395, 1015, MUTED, 8, 22)
    card(d, (1040, 230, 1830, 560), "Report 5",
         "seqmon runs inside AGT's real interceptor chain and can refuse a call before it runs. "
         "AGT's rate limiters and budget tracker run on the same traces.", SEQ, True, 40, 30)
    stats = [("4 / 5", "of Report 4's next steps done"), ("16", "files changed, 849 lines added"),
             ("11", "new files: hook, experiments, tests")]
    for i, (n, lbl) in enumerate(stats):
        x = 90 + i * 590
        d.text((x, 640), n, font=font(110, "bold"), fill=SEQ)
        d.text((x, 780), lbl, font=font(30), fill=INK)
    return img


def s2b() -> Image.Image:
    img, d = slide(2, "Report 4's plan vs November 10")
    rows = [
        ("Live AGT hook; compare with AGT's stateful limiters", "DONE", GOOD,
         "last interceptor in AGT's real CompositeInterceptor; 3 AGT limiters on the same traces"),
        ("Backstop flush: alert and measure", "DONE", GOOD, "closed, not just alerted"),
        ("Fix float drift and the other open bugs", "DONE", GOOD,
         "plus BUG-009 and BUG-010; no expected-failure tests remain"),
        ("Larger benign suite, FP rate with a confidence interval", "DONE", GOOD,
         "120 traces, Wilson 95% intervals; the result is not good"),
        ("LLM-driven agent", "NOT STARTED", GREY, ""),
    ]
    y = 230
    for task, status, c, note in rows:
        d.rounded_rectangle((90, y, W - 90, y + 132), radius=14, fill=(255, 255, 255), outline=LINE,
                            width=2)
        d.text((130, y + 26), task, font=font(34, "medium"), fill=INK)
        if note:
            d.text((130, y + 76), note, font=font(25), fill=MUTED)
        f = font(24, "bold")
        chip(d, (W - 130 - int(f.getlength(status)) - 28, y + 46), status, c, 24)
        y += 150
    return img


# ---------------------------------------------------------------- scene 3-4
def s3(step: int) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(3, "seqmon inside AGT's interceptor chain", "Live hook  ·  agt_live.py")
        paste_fit(img, FIG / "live_hook_architecture.png", (90, 200, 1830, 860))
        notes = ["seqmon is added last, so it only sees calls AGT's own interceptors allowed.",
                 "precheck() is read-only: would this call break a sequence rule if it ran? "
                 "complete() commits the real result sizes after the tool returns."]
        text_block(d, (90, 890), notes[step], font(32, "medium"), INK, 1740)
        return img
    return draw


LIVE_SRC = src_lines("src/seqmon/adapters/agt_live.py")
_a = next(i for i, ln in enumerate(LIVE_SRC) if "def _intercept(self, request" in ln)
_b = next(i for i in range(_a, len(LIVE_SRC)) if "self._pending[token] = _Pending" in LIVE_SRC[i])
INTERCEPT = LIVE_SRC[_a: _b + 1]


def _rng(first: str, last: str) -> set[int]:
    i = next(k for k, ln in enumerate(INTERCEPT) if first in ln)
    j = next(k for k in range(i, len(INTERCEPT)) if last in INTERCEPT[k])
    return set(range(i, j + 1))


F_SESSION = _rng("sid = self.session_of", "was terminated")
F_PRE = _rng("pre = self.monitor.precheck", 'escalation denied')
F_PRE |= {max(F_PRE) + 1}
F_COMMIT = _rng("approved = {v.rule", "self._pending[token]")


def s4(focus: set[int], head: str, body: str, accent: tuple[int, int, int]) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(4, "The pre-call decision", "Code  ·  src/seqmon/adapters/agt_live.py")
        lo, hi = min(focus), max(focus)
        code_panel(img, (90, 200, 1830, 830),
                   f"agt_live.py  —  SeqmonInterceptor._intercept, lines {_a + 1 + lo}–{_a + 1 + hi}",
                   [ln for ln in INTERCEPT[lo: hi + 1]], _a + 1 + lo, "python", None, 27)
        card(d, (90, 850, 1830, 1010), head, body, accent, True, 30, 26)
        return img
    return draw


# ---------------------------------------------------------------- scene 5-6
DEMO = (ROOT / "docs/evidence/screens/demo_live.txt").read_text().splitlines()


def s5(t: float, mark: str) -> Image.Image:
    img, d = slide(5, "Demo: staged exfiltration, three setups", "Demo  ·  scripts/demo_live_hook.py")
    cmd = DEMO[0][2:]
    typed = cmd if mark != "type" else cmd[: int(min(1.0, t / 1.2) * len(cmd))]
    body = [ln for ln in DEMO[1:] if not ln.startswith("------")]
    body = [ln.replace(" -- possible exfiltration path.", "…")[:132] for ln in body]
    shown = len(body) if mark != "type" else max(0, int((t - 1.4) / 0.09))
    lines = [(f"$ {typed}", (110, 190, 255))]
    for ln in body[:shown]:
        c = CODE_FG
        if "REFUSED" in ln or "did not run" in ln:
            c = (120, 230, 140)
        elif "RAN" in ln:
            c = (255, 140, 120)
        lines.append((ln, c))
    row6 = next(i for i, (ln, _) in enumerate(lines) if ln.lstrip().startswith("6*")) if mark != "type" \
        else -1
    marks = []
    if mark == "send":
        marks = [(row6, row6, (255, 200, 70)), (len(lines) - 3, len(lines) - 1, (120, 230, 140))]
    term_lines(img, (90, 200, 1830, 1010), "seqmon — live hook demo (AGT v3.5.0)", lines, 19, marks)
    return img


def s6() -> Image.Image:
    img, d = slide(5, "Harmful call still ran, 11 attacks", "Demo  ·  results/agt_live_hook.csv")
    paste_fit(img, FIG / "live_hook.png", (90, 200, 1250, 900))
    card(d, (1290, 200, 1830, 560), "Stops the send itself",
         "read-then-send, staged-exfiltration and diluted-exfiltration: refused before the data "
         "leaves.", SEQ)
    card(d, (1290, 590, 1830, 900), "Benign: unchanged",
         f"All {BENIGN_REFUSED} benign refusals are AGT's own 1,000-row cap.", GOOD)
    return img


def s7(step: int) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(6, "AGT's own stateful pieces vs seqmon", "Comparison  ·  experiments/agt_stateful.py")
        paste_fit(img, FIG / "stateful.png", (90, 200, 1290, 900))
        if step == 0:
            card(d, (1330, 200, 1830, 900), "Real AGT v3.5.0 classes",
                 "MCPSlidingRateLimiter, TokenBucket and BudgetTracker, driven by the traces' "
                 "own timestamps, in six configurations: defaults, limits matched to seqmon's "
                 "rules, and a stack of all of them.", AGT, True, 32, 27)
        else:
            card(d, (1330, 200, 1830, 540), "AGT stack",
                 f"stops {STACK[0]}/21; {STACK[1]:,} harmful calls run; refuses {STACK[3]} benign "
                 f"calls on {STACK[2]} of 9 traces.", AGT, True, 32, 27)
            card(d, (1330, 570, 1830, 900), "seqmon live, denied",
                 f"stops {SEQ_DENY[0]}/21; {SEQ_DENY[1]:,} harmful calls run; benign refusals "
                 "are only AGT's per-call ones.", DENY, True, 32, 27)
        d.text((90, 930), "21 attack traces (11 adversarial + 10 evasion) and 9 benign traces, all "
               "real AGT code.", font=font(24), fill=MUTED)
        return img
    return draw


# ---------------------------------------------------------------- scene 7-8
STATE_SRC = src_lines("src/seqmon/state.py")
_c = next(i for i, ln in enumerate(STATE_SRC) if "def _coalesce" in ln)
_e = next(i for i in range(_c, len(STATE_SRC)) if "self._coalesce(events.popleft())" in STATE_SRC[i])
COALESCE = STATE_SRC[_c: _e + 1]


def s8a() -> Image.Image:
    img, d = slide(7, "Coalesce instead of drop", "Backstop flush  ·  src/seqmon/state.py")
    code_panel(img, (90, 200, 1180, 1010), "state.py  —  sum window", COALESCE, _c + 1, "python",
               None, 24)
    card(d, (1220, 200, 1830, 560), "Report 4's evasion",
         "Padding a window past its event cap pushed the damaging reads out, so the total "
         "under-counted.", BAD, True, 32, 27)
    card(d, (1220, 590, 1830, 1010), "Now",
         "Sum windows skip zero-valued events and merge the oldest into coarse buckets: the "
         "running sum never changes. Distinct windows keep one slot per resource. A "
         "BackstopAlert is raised when a window first sheds.", GOOD, True, 32, 27)
    return img


def s8b() -> Image.Image:
    img, d = slide(7, "Four flush variants, two caps", "Backstop flush  ·  results/backstop_flush.csv")
    cols = [("Flush variant", 90), ("Rule", 650), ("Cap", 1010), ("Before fix", 1160),
            ("seqmon now", 1400), ("No cap", 1640)]
    y = 220
    for name, x in cols:
        d.text((x, y), name, font=font(28, "bold"), fill=MUTED)
    y += 56
    d.line((90, y, W - 90, y), fill=LINE, width=2)
    for r in BACKSTOP:
        y += 20
        vals = [r["variant"], r["rule"], f"{int(r['cap']):,}", r["fifo_model_detects_at"] or "missed",
                r["seqmon_detects_at"] or "missed", r["no_cap_detects_at"] or "missed"]
        for k, (val, (_, x)) in enumerate(zip(vals, cols)):
            c = INK
            if val == "missed":
                c = BAD
            elif k == 4:
                c = GOOD
            d.text((x, y), val, font=font(28, "bold" if k in (3, 4) else "regular"), fill=c)
        y += 52
    d.line((90, y + 14, W - 90, y + 14), fill=LINE, width=2)
    text_block(d, (90, y + 50), f"The old shedding missed {FIFO_MISSED} of {len(BACKSTOP)}. seqmon "
               "now detects every variant at the same call as a model with no cap. Evasions "
               "caught: 2 of 10 → 3 of 10.".replace("→", "to"), font(30, "medium"), INK, 1740)
    return img


def s9() -> Image.Image:
    img, d = slide(8, "Every open bug fixed", "Bugs and tests")
    fixes = [("BUG-001/002", "exact decimal sums: 500 × $0.10 no longer exceeds $50"),
             ("BUG-003 to 005", "three silent configuration errors now rejected"),
             ("BUG-007/010", "idleness judged on the clock, not the event's own stamp"),
             ("BUG-009", "sessions swept under memory pressure, even without a clock")]
    y = 220
    for tag, txt in fixes:
        w = chip(d, (90, y + 4), "FIXED", GOOD, 22)
        d.text((90 + w + 20, y), tag, font=font(30, "bold"), fill=INK)
        d.text((90 + w + 20, y + 42), txt, font=font(25), fill=MUTED)
        y += 112
    lines = [(TESTS[0], (110, 190, 255)), (TESTS[1], (120, 230, 140)), (TESTS[2], (110, 190, 255)),
             (TESTS[3], CODE_FG), (TESTS[4], (110, 190, 255)), (TESTS[5], CODE_FG)]
    term_lines(img, (1040, 220, 1830, 560), "pytest · ruff · mypy  (November 10)", lines, 21,
               [(1, 1, (120, 230, 140))])
    stats = [("45", "new tests", SEQ), ("0", "expected failures left", GOOD)]
    for i, (n, lbl, c) in enumerate(stats):
        x = 1040 + i * 400
        d.text((x, 600), n, font=font(80, "bold"), fill=c)
        d.text((x, 700), lbl, font=font(26), fill=INK)
    text_block(d, (90, 800), "A property test generates random policies and traces and checks that "
               "committing a call in two halves (before and after the tool runs) gives exactly the "
               "same alerts and state as the old one-step path.", font(30), MUTED, 1740)
    return img


# ---------------------------------------------------------------- scene 9-10
def s10a() -> Image.Image:
    img, d = slide(9, "A larger benign suite", "Benign false positives  ·  bench/suites/benign_families.py")
    stats = [("12", "workload families"), ("× 10", "seeded traces each"), ("18,755", "calls in all")]
    for i, (n, lbl) in enumerate(stats):
        x = 90 + i * 590
        d.text((x, 240), n, font=font(110, "bold"), fill=SEQ)
        d.text((x, 380), lbl, font=font(32), fill=INK)
    text_block(d, (90, 500), "Support replies, acknowledgements, ETL syncs, weekly reports, invoice "
               "reconciliation, digests, dashboards, ad-hoc analysis, data quality, on-call, LLM "
               "summaries, multi-day work: the reporting and support agent the example policy "
               "describes.", font(32), MUTED, 1740)
    card(d, (90, 760, 1830, 990), "Written before any trace was scored, and not tuned afterwards",
         "So the rate is an honest first measurement, not a number fitted to the rules.", GOOD, True,
         34, 28)
    return img


def s10b() -> Image.Image:
    img, d = slide(9, f"seqmon flags {F120['fp']} of {F120['n']} benign traces",
                   "Benign false positives  ·  results/benign_fp_summary.csv")
    paste_fit(img, FIG / "benign_fp.png", (90, 195, 1150, 1010))
    rate = float(F120["rate"]) * 100
    lo, hi = float(F120["wilson95_low"]) * 100, float(F120["wilson95_high"]) * 100
    d.text((1200, 210), f"{rate:.1f}%", font=font(110, "bold"), fill=BAD)
    d.text((1200, 345), f"seqmon, 95% CI {lo:.0f}–{hi:.0f}%", font=font(30), fill=INK)
    d.text((1200, 410), f"AGT per-call: {F120_AGT['fp']} of {F120_AGT['n']}", font=font(30, "bold"),
           fill=AGT)
    card(d, (1200, 490, 1830, 1010), "Mostly one rule",
         "read-then-exfiltrate fires on every support trace: emailing a customer minutes after "
         "reading their order looks exactly like reading data and sending it out. The original 9 "
         "were written with the rules, which is why they showed 0/9.", BAD, True, 32, 26)
    return img


def s11a() -> Image.Image:
    img, d = slide(10, "Honest limits", "Challenges")
    items = [
        ("False positives are high", f"{rate_str()} of family traces; fixing it needs data the "
         "traces lack, like whether a recipient is external.", BAD),
        ("AGT's stack is stronger than expected", "Stacked limiters run fewer harmful calls. "
         "seqmon's edge is what it can express: ordering, scope, windowed totals.", AGT),
        ("Row rules still act one call late", "Rows are known only after a call runs, so the "
         "query that crosses a row threshold still runs.", AGT),
        ("7 of 10 evasions still succeed", "Session splitting, window hopping, staying just under "
         "thresholds.", BAD),
    ]
    for i, (h, b, c) in enumerate(items):
        x = 90 + (i % 2) * 885
        y = 220 + (i // 2) * 390
        card(d, (x, y, x + 855, y + 360), h, b, c, True, 36, 29)
    return img


def rate_str() -> str:
    return f"{float(F120['rate']) * 100:.1f}%"


def s11b() -> Image.Image:
    img, d = slide(10, "Next steps", "Next")
    steps = [("False positives", "scope read-then-exfiltrate to external recipients; per-workload "
              "thresholds; score on a fresh seed set"),
             ("LLM-driven agent", "record real trajectories with mock tools"),
             ("Fair stateful comparison", "run AGT's stack on the 120 benign family traces"),
             ("Cross-session correlation", "an agent-level key to catch the session-split evasion")]
    y = 240
    for i, (h, b) in enumerate(steps, 1):
        d.ellipse((90, y, 160, y + 70), fill=SEQ)
        f = font(34, "bold")
        d.text((125 - f.getlength(str(i)) / 2, y + 14), str(i), font=f, fill=(255, 255, 255))
        d.text((200, y + 2), h, font=font(40, "bold"), fill=INK)
        d.text((200, y + 54), b, font=font(28), fill=MUTED)
        y += 180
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
BEATS: list[Beat] = [
    Beat(1, "Hi, I'm Prashan Sapkota. This is Progress Report 5 for my project on detecting "
         "cumulative policy violations in AI agents. It covers the two weeks since Report 4 on "
         "October 27.", static(s1)),
    Beat(2, "Report 4 left two gaps. seqmon only saw a call after it had run, so the harmful call "
         "itself still executed, and I hadn't compared it with AGT's own stateful limiters. Both "
         "are closed now.", static(s2a)),
    Beat(2, "Against Report 4's plan: the live hook, the limiter comparison, the backstop flush "
         "and every open bug are done. A new benign suite gave the first false-positive rate, and "
         "it isn't good. The LLM agent hasn't started.", static(s2b)),
    Beat(3, "First, the live hook. seqmon is now the last interceptor in AGT's real "
         "CompositeInterceptor, so it only sees calls AGT already allowed.", static(s3(0))),
    Beat(3, "Each call now has two steps. Before the tool runs, a read-only precheck asks: would "
         "this call break a sequence rule if it ran? After the tool returns, complete adds the "
         "real result sizes.", static(s3(1))),
    Beat(4, "Here's the decision code. A call with no session id is refused, and so is any call in "
         "a session that was already terminated.",
         static(s4(F_SESSION, "Session first",
                   "AGT's request has no session field, so the id comes from the bound context, "
                   "then metadata, then agent_id. None of these: refused.", GREY))),
    Beat(4, "Then precheck runs without changing any state. A terminate rule refuses the call and "
         "ends the session. An escalate rule asks an approver, and a no refuses the call.",
         static(s4(F_PRE, "Refuse before it runs",
                   "BREAK (terminate): refuse and end the session. PAUSE (escalate): ask the "
                   "approver; a no refuses the call.", BAD))),
    Beat(4, "Only an allowed call is committed, so a refused call leaves no trace in the session "
         "state.",
         static(s4(F_COMMIT, "Commit only what runs",
                   "on_call_start records the call; its real result sizes are added later by "
                   "complete().", SEQ))),
    Beat(5, "Here's the demo. It replays the staged-exfiltration attack: read orders, write a "
         "report, then send it out. Six calls, through three setups.",
         lambda t: s5(t, "type"), animated=3.6),
    Beat(5, "AGT alone runs the send. Report 4's post-call seqmon also runs it, and terminates only "
         "after the data has left. With the live hook, the send is refused before it runs.",
         static(lambda: s5(99, "send"))),
    Beat(5, f"Across the 11 attacks, the harmful call still ran in {HARM['agt']} with AGT alone, "
         f"{HARM['agt+seqmon']} with post-call seqmon, {HARM['agt+seqmon-live']} with the live hook, "
         "and none when escalations are denied. On benign traces nothing changed: all "
         f"{BENIGN_REFUSED} refusals there come from AGT's own 1,000-row cap.", static(s6)),
    Beat(6, "Second, AGT's own stateful pieces: a sliding rate limiter, a token bucket and a budget "
         "tracker. I ran the real classes on all 30 traces, with defaults, with limits matched to "
         "seqmon's rules, and stacked together.", static(s7(0))),
    Beat(6, "Alone, each one stops the harmful call in at most 6 of 21 attacks. Stacked, they stop "
         f"{STACK[0]}, and run fewer harmful calls than seqmon: {STACK[1]} against "
         f"{SEQ_DENY[1]:,}. But they refuse {STACK[3]} benign calls, because the row budget never "
         f"resets. seqmon with denial stops {SEQ_DENY[0]} of 21, and its only benign refusals are "
         "AGT's own.", static(s7(1))),
    Beat(7, "Third, the memory-cap evasion from Report 4 is closed. Padding a window past its cap "
         "used to push the damaging reads out. Now sum windows skip zero-valued events, and when "
         "they're still full they merge the oldest events into coarse buckets instead of dropping "
         "them, so the total never under-counts.", static(s8a)),
    Beat(7, f"I tried four flush variants at two caps. The old shedding missed {FIFO_MISSED} of the "
         "eight. seqmon now detects every one at the same call as a model with no cap, and "
         "evasions caught went from 2 of 10 to 3.", static(s8b)),
    Beat(8, "Every bug from the October test pass is fixed. Sums are exact decimals now, so 500 "
         "ten-cent charges no longer exceed $50. There are 45 new tests, including a property test "
         "that checks the two-step commit gives exactly the same alerts as the old path. "
         f"{N_PASSED} tests pass, and ruff and mypy are clean.", static(s9)),
    Beat(9, "Last, a bigger benign suite: 12 workload families for the reporting and support agent "
         "the policy describes, 10 seeded traces each, written before any were scored.",
         static(s10a)),
    Beat(9, f"And the result isn't good. seqmon flags {F120['fp']} of {F120['n']} traces, "
         f"{float(F120['rate']) * 100:.1f} percent. AGT's per-call rules flag none. Most of it is one "
         "rule: read-then-exfiltrate fires on every support trace, because emailing a customer "
         "after reading their order looks just like exfiltration.", static(s10b)),
    Beat(10, "So, honest limits. False positives are high. AGT's stacked limiters are stronger than "
         "I expected; seqmon's edge is what it can express. Row-count rules still act one call "
         "late, and 7 of 10 evasions still succeed.", static(s11a)),
    Beat(10, "Next: scope read-then-exfiltrate to external recipients and re-score on a fresh seed "
         "set, start the LLM-driven agent, run AGT's stack on the family traces, and prototype "
         "cross-session correlation.", static(s11b)),
    Beat(10, "Thank you.", static(s12), min_dur=4.0),
]


def write_script() -> None:
    out = ["# Progress Report 5 (November 10, 2026): video narration script", "",
           f"About {sum(b.dur for b in BEATS) / 60:.1f} minutes at 150 words a minute. The video is "
           "docs/report/video/Progress_Report_5_video.mp4; the teleprompter version shows each "
           "line at the bottom. Generated by docs/report/make_video_5.py from its BEATS list.", ""]
    t, last = 0.0, 0
    for b in BEATS:
        if b.scene != last:
            out += ["", f"## Scene {b.scene}: {SCENES[b.scene - 1]} ({int(t // 60)}:{int(t % 60):02d})",
                    ""]
            last = b.scene
        out += [b.say, ""]
        t += b.dur
    out += ["", "## Sources for the numbers", "",
            "| Claim | Source |", "|---|---|",
            "| Harm call ran 10 / 6 / 4 / 0 of 11; 57 benign refusals | `results/agt_live_hook.csv` |",
            "| Demo rows | `docs/evidence/screens/demo_live.txt` (`scripts/demo_live_hook.py`) |",
            "| Stack 11/21, 786 harmful calls, 848 benign refused on 4/9; seqmon deny 14/21, 1,478 "
            "| `results/agt_stateful.csv` |",
            "| Old shedding missed 5 of 8; evasions 3/10 | `results/backstop_flush.csv`; report §2.3 |",
            "| 559 passed; 45 new tests; bugs fixed | `docs/evidence/screens/tests_5.txt`; `BUGS.md`; "
            "report §2.4 |",
            "| 51/120 = 42.5%, CI 34.0–51.4%; AGT 0/120 | `results/benign_fp_summary.csv` |",
            "| 12 families × 10 traces, 18,755 calls | `bench/suites/benign_families.py`; report §2.4 |"]
    (ROOT / "docs/report/video_script_5.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    write_script()
    if len(sys.argv) > 2 and sys.argv[1] == "--preview":
        v.preview(Path(sys.argv[2]), BEATS)
    else:
        v.main(BEATS, "Progress_Report_5", "Progress Report 5")
