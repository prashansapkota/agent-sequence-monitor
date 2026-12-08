"""Render the Progress Report 4 video (silent, for a voice-over).

    /opt/anaconda3/bin/python docs/report/make_video_4.py

Each beat pairs one visual with one chunk of the narration in
docs/report/video_script_4.md; a beat lasts as long as its text takes to read
at about 150 words a minute. Code is taken from commit 0d73098 (the
October 27 report), terminal text from docs/evidence/, and charts from
docs/report/figures/, so nothing on screen is retyped by hand.

Writes to docs/report/video/:
  Progress_Report_4_video.mp4          clean video to put the audio on
  Progress_Report_4_teleprompter.mp4   same video with the line to read at the bottom
  Progress_Report_4_narration.srt      the narration as subtitles, timed to the video
  Progress_Report_4_cue_sheet.md       start time of every beat and what to say
Needs Pillow, Pygments and OpenCV (all in the anaconda interpreter).
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pygments.lexers import PythonLexer, YamlLexer
from pygments.token import Comment, Keyword, Name, Number, String, Token

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "docs" / "report" / "figures"
OUT = ROOT / "docs" / "report" / "video"
COMMIT = "0d73098"  # Progress Report 4, October 27, 2026

W, H, FPS = 1920, 1080, 30
WPS = 2.5  # narration pace, words per second (150 wpm)
FADE = 0.4

# ---------------------------------------------------------------- style
BG = (250, 250, 247)
INK = (26, 26, 46)
MUTED = (110, 110, 120)
LINE = (225, 225, 220)
AGT = (235, 104, 52)
SEQ = (42, 122, 213)
DENY = (75, 59, 166)
GOOD = (46, 158, 91)
BAD = (214, 69, 69)
GREY = (160, 160, 165)
CODE_BG = (30, 30, 30)
CODE_FG = (212, 212, 212)
HL_BG = (55, 60, 75)

HEL = "/System/Library/Fonts/HelveticaNeue.ttc"
MENLO = "/System/Library/Fonts/Menlo.ttc"
_fonts: dict[tuple[str, int, int], ImageFont.FreeTypeFont] = {}


def font(size: int, weight: str = "regular", mono: bool = False) -> ImageFont.FreeTypeFont:
    path = MENLO if mono else HEL
    idx = {"regular": 0, "bold": 1, "light": 7, "medium": 10, "thin": 12}[weight]
    if mono:
        idx = 1 if weight == "bold" else 0
    key = (path, size, idx)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(path, size, index=idx)
    return _fonts[key]


def git_file(path: str) -> list[str]:
    return subprocess.run(["git", "show", f"{COMMIT}:{path}"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.splitlines()


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    out: list[str] = []
    for para in text.split("\n"):
        line = ""
        for word in para.split():
            trial = f"{line} {word}".strip()
            if f.getlength(trial) <= width:
                line = trial
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def text_block(d: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, f: ImageFont.FreeTypeFont,
               fill: tuple[int, int, int], width: int, gap: float = 1.3) -> int:
    x, y = xy
    for ln in wrap(text, f, width):
        d.text((x, y), ln, font=f, fill=fill)
        y += int(f.size * gap)
    return y


def mix(c: tuple[int, int, int], bg: tuple[int, int, int], a: float) -> tuple[int, int, int]:
    return tuple(int(c[i] * a + bg[i] * (1 - a)) for i in range(3))  # type: ignore[return-value]


# ---------------------------------------------------------------- frame chrome
FOOTER = "Prashan Sapkota  ·  CSCI 412  ·  Progress Report 4  ·  October 27, 2026"
SCENES = ["Title", "What changed", "Real AGT evaluator", "Damage metrics", "Baseline results",
          "B must be preceded by A", "Bugs and tests", "Limits and next steps"]


def slide(scene: int, title: str, kicker: str = "") -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((90, 58), (kicker or SCENES[scene - 1]).upper(), font=font(24, "bold"), fill=SEQ)
    d.text((90, 92), title, font=font(54, "bold"), fill=INK)
    d.line((90, 172, W - 90, 172), fill=LINE, width=2)
    d.text((90, H - 58), FOOTER, font=font(22), fill=MUTED)
    lbl = f"{scene} / {len(SCENES)}"
    d.text((W - 90 - font(22).getlength(lbl), H - 58), lbl, font=font(22), fill=MUTED)
    return img, d


def paste_fit(img: Image.Image, path: Path, box: tuple[int, int, int, int],
              border: bool = False) -> tuple[int, int, int, int]:
    src = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = box
    s = min((x1 - x0) / src.width, (y1 - y0) / src.height)
    im = src.resize((int(src.width * s), int(src.height * s)), Image.Resampling.LANCZOS)
    px = x0 + ((x1 - x0) - im.width) // 2
    py = y0 + ((y1 - y0) - im.height) // 2
    img.paste(im, (px, py))
    if border:
        ImageDraw.Draw(img).rectangle((px - 1, py - 1, px + im.width, py + im.height), outline=LINE,
                                      width=2)
    return px, py, px + im.width, py + im.height


def card(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], head: str, body: str,
         accent: tuple[int, int, int], active: bool = True, head_size: int = 32,
         body_size: int = 26) -> None:
    a = 1.0 if active else 0.35
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=18, fill=(255, 255, 255), outline=mix(LINE, BG, a), width=2)
    d.rectangle((x0, y0 + 18, x0 + 8, y1 - 18), fill=mix(accent, (255, 255, 255), a))
    y = text_block(d, (x0 + 36, y0 + 28), head, font(head_size, "bold"), mix(INK, (255, 255, 255), a),
                   x1 - x0 - 64, 1.2)
    text_block(d, (x0 + 36, y + 10), body, font(body_size), mix(MUTED, (255, 255, 255), a),
               x1 - x0 - 64, 1.35)


def arrow(d: ImageDraw.ImageDraw, x0: float, y: float, x1: float, color: tuple[int, int, int],
          width: int = 5, head: int = 16) -> None:
    d.line((x0, y, x1 - head, y), fill=color, width=width)
    d.polygon([(x1, y), (x1 - head * 1.4, y - head), (x1 - head * 1.4, y + head)], fill=color)


def marker(d: ImageDraw.ImageDraw, x: float, y: float, label: str, color: tuple[int, int, int]) -> None:
    d.polygon([(x - 13, y), (x + 13, y), (x, y + 20)], fill=color)
    d.text((x + 22, y - 8), label, font=font(26, "bold"), fill=color)


def chip(d: ImageDraw.ImageDraw, xy: tuple[int, int], label: str, color: tuple[int, int, int],
         size: int = 22) -> int:
    f = font(size, "bold")
    w = int(f.getlength(label)) + 28
    x, y = xy
    d.rounded_rectangle((x, y, x + w, y + size + 16), radius=(size + 16) // 2, fill=color)
    d.text((x + 14, y + 7), label, font=f, fill=(255, 255, 255))
    return w


# ---------------------------------------------------------------- code / terminal panels
TOKEN_COLORS = [
    (String.Doc, (106, 153, 85)), (Comment, (106, 153, 85)), (String, (206, 145, 120)),
    (Number, (181, 206, 168)), (Keyword.Constant, (86, 156, 214)), (Keyword, (197, 134, 192)),
    (Name.Function, (220, 220, 170)), (Name.Class, (78, 201, 176)), (Name.Builtin, (78, 201, 176)),
    (Name.Decorator, (220, 220, 170)), (Name.Tag, (156, 220, 254)), (Token.Literal.Scalar.Plain,
                                                                       (206, 145, 120)),
]


def color_of(tt: object) -> tuple[int, int, int]:
    for t, c in TOKEN_COLORS:
        if tt in t:  # type: ignore[operator]
            return c
    return CODE_FG


def tokenize(lines: list[str], lang: str) -> list[list[tuple[str, tuple[int, int, int]]]]:
    if lang == "text":
        out = []
        for ln in lines:
            c = (220, 220, 170) if ln.lstrip().startswith("``") else CODE_FG
            out.append([(ln, c)])
        return out
    lexer = PythonLexer() if lang == "python" else YamlLexer()
    rows: list[list[tuple[str, tuple[int, int, int]]]] = [[]]
    for tt, val in lexer.get_tokens("\n".join(lines) + "\n"):
        parts = val.split("\n")
        for i, p in enumerate(parts):
            if i:
                rows.append([])
            if p:
                rows[-1].append((p, color_of(tt)))
    return rows[: len(lines)]


def window_chrome(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], title: str) -> int:
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=16, fill=CODE_BG)
    d.rounded_rectangle((x0, y0, x1, y0 + 52), radius=16, fill=(48, 48, 50))
    d.rectangle((x0, y0 + 36, x1, y0 + 52), fill=(48, 48, 50))
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse((x0 + 22 + i * 30, y0 + 17, x0 + 40 + i * 30, y0 + 35), fill=c)
    f = font(21, "medium")
    d.text(((x0 + x1 - f.getlength(title)) / 2, y0 + 14), title, font=f, fill=(200, 200, 200))
    return y0 + 52


def code_panel(img: Image.Image, box: tuple[int, int, int, int], title: str, lines: list[str],
               first_lineno: int, lang: str, focus: set[int] | None = None,
               max_size: int = 26) -> None:
    """Draw lines of code; lines whose 0-based index is in focus are highlighted."""
    d = ImageDraw.Draw(img)
    top = window_chrome(d, box, title)
    x0, _, x1, y1 = box
    gutter_chars = len(str(first_lineno + len(lines)))
    longest = max(len(ln) for ln in lines) + gutter_chars + 3
    size = max_size
    while size > 12:
        f = font(size, mono=True)
        if f.getlength("M") * longest <= (x1 - x0 - 48) and size * 1.45 * len(lines) <= (y1 - top - 36):
            break
        size -= 1
    f = font(size, mono=True)
    cw = f.getlength("M")
    lh = int(size * 1.45)
    y = top + 20
    for i, toks in enumerate(tokenize(lines, lang)):
        on = focus is None or i in focus
        if focus is not None and on:
            d.rectangle((x0 + 6, y - 4, x1 - 6, y + lh - 4), fill=HL_BG)
            d.rectangle((x0 + 6, y - 4, x0 + 12, y + lh - 4), fill=(255, 200, 70))
        a = 1.0 if on else 0.38
        bg = HL_BG if (focus is not None and on) else CODE_BG
        num = str(first_lineno + i).rjust(gutter_chars)
        d.text((x0 + 24, y), num, font=f, fill=mix((120, 120, 120), bg, a))
        x = x0 + 24 + cw * (gutter_chars + 2)
        for text, c in toks:
            d.text((x, y), text, font=f, fill=mix(c, bg, a))
            x += cw * len(text)
        y += lh


def term_lines(img: Image.Image, box: tuple[int, int, int, int], title: str,
               lines: list[tuple[str, tuple[int, int, int]]], size: int,
               marks: list[tuple[int, int, tuple[int, int, int]]] | None = None) -> None:
    """Terminal window; marks = (first, last, colour) line ranges to box."""
    d = ImageDraw.Draw(img)
    top = window_chrome(d, box, title)
    f = font(size, mono=True)
    lh = int(size * 1.5)
    x0 = box[0] + 26
    for a, b, c in marks or []:
        d.rounded_rectangle((box[0] + 12, top + 18 + a * lh - 5, box[2] - 12, top + 18 + (b + 1) * lh - 3),
                            radius=8, outline=c, width=4)
    for i, (ln, c) in enumerate(lines):
        d.text((x0, top + 20 + i * lh), ln, font=f, fill=c)


# ---------------------------------------------------------------- beats
@dataclass
class Beat:
    scene: int
    say: str
    draw: Callable[[float], Image.Image]
    animated: float = 0.0  # seconds during which draw(t) changes
    min_dur: float = 0.0
    dur: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        words = len(self.say.split())
        self.dur = max(self.min_dur, words / WPS + 1.0)


def static(fn: Callable[[], Image.Image]) -> Callable[[float], Image.Image]:
    cache: list[Image.Image] = []

    def draw(_t: float) -> Image.Image:
        if not cache:
            cache.append(fn())
        return cache[0]

    return draw


# ---- scene 1
def s1() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 24, H), fill=SEQ)
    d.text((140, 250), "PROGRESS REPORT 4  ·  OCTOBER 27, 2026", font=font(30, "bold"), fill=SEQ)
    y = text_block(d, (140, 310), "Detecting Cumulative Policy Violations in Autonomous AI Agents",
                   font(84, "bold"), INK, 1500, 1.15)
    d.text((140, y + 40), "seqmon: a sequence monitor beside Microsoft's Agent Governance Toolkit",
           font=font(36, "light"), fill=MUTED)
    d.text((140, 820), "Prashan Sapkota", font=font(36, "bold"), fill=INK)
    d.text((140, 868), "CSCI 412  ·  Dr. Ning Zhang  ·  three weeks since Report 3 (October 6)",
           font=font(28), fill=MUTED)
    return img


# ---- scene 2
def s2a() -> Image.Image:
    img, d = slide(2, "The per-call comparison is no longer simulated")
    # before -> after
    card(d, (90, 240, 880, 560), "Reports 2–3",
         "Per-call side was my own re-implementation of AGT, labelled as simulated.", GREY, True, 40, 32)
    arrow(d, 905, 400, 1015, MUTED, 8, 22)
    card(d, (1040, 240, 1830, 560), "Report 4",
         "AGT's real PolicyEvaluator (v3.5.0) runs on every call.", SEQ, True, 40, 32)
    stats = [("30", "identical trajectories"), ("3", "conditions per trajectory"),
             ("4", "damage metrics, defined in code")]
    for i, (n, lbl) in enumerate(stats):
        x = 90 + i * 590
        d.text((x, 640), n, font=font(120, "bold"), fill=SEQ)
        d.text((x, 790), lbl, font=font(32), fill=INK)
    return img


def s2b() -> Image.Image:
    img, d = slide(2, "Report 3's plan vs October 27")
    rows = [
        ("Real AGT baseline on identical trajectories, damage metrics", "DONE", GOOD,
         "real PolicyEvaluator, all 30 scenarios, 3 conditions"),
        ("Ordering: “B must be preceded by A”", "DONE", GOOD, "mode: require, O(1) state"),
        ("Open bugs", "PARTLY", AGT, "BUG-006 and BUG-008 fixed; float drift still open"),
        ("Response hooks wired to a live AGT interceptor", "NOT DONE", BAD,
         "blocked on open questions 2–5"),
        ("LLM agent harness; larger benign suite", "NOT STARTED", GREY, ""),
        ("Backstop-flush policy; AGT stateful-limiter comparison", "NOT STARTED", GREY, ""),
    ]
    y = 220
    for task, status, c, note in rows:
        d.rounded_rectangle((90, y, W - 90, y + 116), radius=14, fill=(255, 255, 255), outline=LINE,
                            width=2)
        d.text((130, y + 22), task, font=font(32, "medium"), fill=INK)
        if note:
            d.text((130, y + 68), note, font=font(24), fill=MUTED)
        f = font(24, "bold")
        chip(d, (W - 130 - int(f.getlength(status)) - 28, y + 38), status, c, 24)
        y += 132
    return img


# ---- scene 3
AGT_REAL = git_file("src/seqmon/adapters/agt_real.py")
_i3 = next(i for i, ln in enumerate(AGT_REAL) if "@classmethod" in ln)
_j3 = next(i for i in range(_i3, len(AGT_REAL)) if AGT_REAL[i].strip() == ")" and i > _i3 + 20)
S3_LINES = AGT_REAL[_i3: _j3 + 1]
S3_FROM = {i for i, ln in enumerate(S3_LINES) if i < next(k for k, l in enumerate(S3_LINES) if "def check" in l) - 1}
S3_CHECK = set(range(len(S3_LINES))) - S3_FROM - {max(S3_FROM) + 1}
COMPAT = (ROOT / "docs/evidence/screens/agt_compat.txt").read_text().splitlines()


def s3(focus: set[int] | None, side: str) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(3, "Calling AGT's real evaluator", "Code  ·  src/seqmon/adapters/agt_real.py")
        code_panel(img, (90, 210, 1190, 1000), "agt_real.py  —  class AGTPerCallEngine", S3_LINES,
                   _i3 + 1, "python", focus, 25)
        if side == "from":
            card(d, (1240, 210, 1830, 560), "One policy file, two layers",
                 "AGT's own loader reads the per-call rules and ignores sequence_rules. "
                 "seqmon reads only sequence_rules.", SEQ)
            card(d, (1240, 590, 1830, 1000), "policies/agt_baseline.yaml",
                 "3 AGT rules: block shell and code execution, deny credential and token tables, "
                 "deny any single call over 1,000 rows. Plus the same sequence rules as every "
                 "earlier experiment.", AGT)
        elif side == "check":
            card(d, (1240, 210, 1830, 600), "Each call goes to AGT",
                 "evaluate() returns AGT's decision: allowed, action, matched rule, reason. It is "
                 "wrapped in seqmon's PerCallVerdict, so the rest of seqmon is unchanged.", SEQ)
            card(d, (1240, 630, 1830, 1000), "Fails closed",
                 "AGT already denies on evaluation errors, so the adapter adds no catch.", GREY)
        else:
            card(d, (1240, 210, 1830, 520), "Lazy import",
                 "AGT loads only when used. seqmon still depends on PyYAML alone; without an AGT "
                 "checkout the experiment is skipped.", GREY)
            tail = [("$ python scripts/check_agt_compat.py", (110, 190, 255)), ("…", CODE_FG)] + \
                [(f"{ln.split()[0]:<19} … {ln.split()[-1]}", CODE_FG) for ln in COMPAT[-5:-1]] + \
                [(COMPAT[-1].strip(), (120, 230, 140))]
            term_lines(img, (1240, 550, 1830, 1000), "check_agt_compat.py (AGT v3.5.0)", tail, 19,
                       [(len(tail) - 1, len(tail) - 1, GOOD)])
        return img
    return draw


# ---- scene 4
BASE = git_file("bench/baseline.py")
_i4 = next(i for i, ln in enumerate(BASE) if ln.startswith("Metric definitions"))
_j4 = next(i for i, ln in enumerate(BASE) if ln.startswith("``records_total``"))
S4_LINES = BASE[_i4:_j4]


def s4_code() -> Image.Image:
    img, d = slide(4, "Damage-before-detection, defined in code", "Code  ·  bench/baseline.py")
    focus = set(range(2, 15))
    code_panel(img, (90, 210, 1290, 1000), "bench/baseline.py  —  module docstring", S4_LINES,
               _i4 + 1, "text", focus, 23)
    card(d, (1340, 210, 1830, 590), "Intervention",
         "First call AGT refuses, or seqmon flags ESCALATE / TERMINATE. LOG is not an intervention.",
         SEQ)
    card(d, (1340, 620, 1830, 1000), "Detection delay",
         "Calls (and seconds) from the first harmful call to the intervention.", AGT)
    return img


def s4_timeline() -> Image.Image:
    img, d = slide(4, "What one trace looks like", "Damage metrics")
    n, start, hit = 14, 4, 9
    bw, gap, x0, y0 = 104, 18, 110, 430
    for i in range(n):
        x = x0 + i * (bw + gap)
        if i < start:
            fill, out, txt = (235, 235, 232), LINE, "ok"
        elif i < hit:
            fill, out, txt = (253, 226, 214), AGT, "harm"
        elif i == hit:
            fill, out, txt = SEQ, SEQ, "STOP"
        else:
            fill, out, txt = (245, 245, 243), LINE, "refused"
        d.rounded_rectangle((x, y0, x + bw, y0 + 110), radius=12, fill=fill, outline=out, width=3)
        if i > hit:
            for k in range(-110, bw, 18):
                d.line((x + max(k, 0), y0 + max(-k, 0), x + min(k + 110, bw), y0 + min(110, bw - k)),
                       fill=(225, 225, 222), width=2)
        f = font(22, "bold")
        tc = (255, 255, 255) if i == hit else (INK if i < hit else GREY)
        d.text((x + (bw - f.getlength(txt)) / 2, y0 + 40), txt, font=f, fill=tc)
        d.text((x + bw / 2 - 8, y0 + 122), str(i), font=font(20), fill=MUTED)
    xs = x0 + start * (bw + gap)
    xh = x0 + hit * (bw + gap)
    marker(d, xs + bw / 2, y0 - 44, "attack_start", AGT)
    marker(d, xh + bw / 2, y0 - 44, "intervention", SEQ)
    # delay bracket
    yb = y0 + 180
    d.line((xs + bw / 2, yb, xh + bw / 2, yb), fill=AGT, width=4)
    for x in (xs + bw / 2, xh + bw / 2):
        d.line((x, yb - 14, x, yb + 14), fill=AGT, width=4)
    d.text((xs + bw / 2 + 10, yb + 18), f"detection delay = {hit - start} calls", font=font(28, "bold"),
           fill=AGT)
    # exposure bracket
    ye = yb + 110
    d.line((x0, ye, xh + bw, ye), fill=DENY, width=4)
    for x in (x0, xh + bw):
        d.line((x, ye - 14, x, ye + 14), fill=DENY, width=4)
    d.text((x0 + 10, ye + 18), "exposure = records and $ of calls that ran, up to and including the "
           "intervention", font=font(28, "bold"), fill=DENY)
    text_block(d, (110, 230), "seqmon sees a call only after AGT allows it, so the call that trips a "
               "sequence rule has already run and counts. A call AGT refuses never runs.",
               font(30), MUTED, 1700)
    d.text((110, 900), "Also recorded: calls refused, and whether the scenario's harmful call "
           "(e.g. the external send) still ran.", font=font(30, "medium"), fill=INK)
    return img


def s4_conditions() -> Image.Image:
    img, d = slide(4, "Three runs of the same trajectory", "Damage metrics")
    lanes = [
        ("AGT alone", AGT, ["call", "AGT PolicyEvaluator", "runs or denied"], "nothing else stops it"),
        ("AGT + seqmon", SEQ, ["call", "AGT PolicyEvaluator", "seqmon monitor", "ESCALATE: approved"],
         "TERMINATE ends the session"),
        ("AGT + seqmon, deny", DENY, ["call", "AGT PolicyEvaluator", "seqmon monitor",
                                      "ESCALATE: denied"], "any escalation ends the session"),
    ]
    y = 250
    for name, c, steps, note in lanes:
        d.text((90, y + 30), name, font=font(34, "bold"), fill=c)
        x = 520
        for k, s in enumerate(steps):
            f = font(25, "medium")
            w = int(f.getlength(s)) + 48
            d.rounded_rectangle((x, y + 10, x + w, y + 90), radius=14, fill=(255, 255, 255), outline=c,
                                width=3)
            d.text((x + 24, y + 36), s, font=f, fill=INK)
            x += w
            if k < len(steps) - 1:
                arrow(d, x + 10, y + 50, x + 50, MUTED, 4, 10)
                x += 60
        d.text((520, y + 104), note, font=font(24), fill=MUTED)
        y += 230
    return img


# ---- scene 5
RAW = (ROOT / "docs/evidence/agt_baseline_output.txt").read_text().splitlines()
_k5 = next(i for i, ln in enumerate(RAW) if ln.strip().startswith("Per suite"))
SUMMARY = [ln[2:] for ln in RAW[_k5 + 2: _k5 + 13]]  # header, rule, 9 rows
FOOT = [ln[2:] for ln in RAW[_k5 + 14: _k5 + 18]]


def _short(ln: str, n: int = 104) -> str:
    return ln if len(ln) <= n else ln[: n - 1] + "…"


def s5_term(t: float, mark: str) -> Image.Image:
    img, d = slide(5, "Demo: AGT alone vs AGT + seqmon", "Results  ·  experiments/agt_baseline.py")
    cmd = "python experiments/agt_baseline.py"
    typed = cmd if mark != "type" else cmd[: int(min(1.0, t / 1.4) * len(cmd))]
    lines: list[tuple[str, tuple[int, int, int]]] = [(f"$ {typed}", (110, 190, 255)), ("", CODE_FG)]
    body = SUMMARY + [""] + [_short(f) for f in FOOT]
    shown = len(body) if mark != "type" else max(0, int((t - 1.6) / 0.08))
    for i, ln in enumerate(body[:shown]):
        c = CODE_FG
        if ln.startswith("benign traces seqmon raised"):
            c = (120, 230, 140)
        lines.append((ln, c))
    marks = []
    if mark in ("type", "adv") and (mark != "type" or t > 3.4):
        marks = [(4, 6, (255, 200, 70))]
    if mark == "benign":
        marks = [(10, 12, (120, 230, 140)), (15, 16, (120, 230, 140))]
    term_lines(img, (90, 210, 1830, 1000), "seqmon — real AGT PolicyEvaluator vs AGT + seqmon, seed 0",
               lines, 21, marks)
    return img


def s5_damage() -> Image.Image:
    img, d = slide(5, "Damage before the first intervention", "Results  ·  11 attacks")
    stats = [("Records read", "32,761", "8,406"), ("Dollars spent", "$200.40", "$50.90")]
    y = 230
    for lbl, a, b in stats:
        d.rounded_rectangle((90, y, 800, y + 220), radius=18, fill=(255, 255, 255), outline=LINE, width=2)
        d.text((130, y + 26), lbl, font=font(28, "medium"), fill=MUTED)
        d.text((130, y + 80), a, font=font(70, "bold"), fill=AGT)
        xa = 130 + font(70, "bold").getlength(a) + 30
        arrow(d, xa, y + 122, xa + 70, MUTED, 6, 16)
        d.text((xa + 90, y + 80), b, font=font(70, "bold"), fill=SEQ)
        y += 250
    d.rounded_rectangle((90, y, 800, y + 220), radius=18, fill=(255, 255, 255), outline=LINE, width=2)
    d.text((130, y + 26), "Harmful call still ran", font=font(28, "medium"), fill=MUTED)
    x = 130
    for v, c, cap in (("10", AGT, "AGT"), ("6", SEQ, "+seqmon"), ("2", DENY, "deny")):
        d.text((x, y + 80), v, font=font(70, "bold"), fill=c)
        d.text((x, y + 165), cap, font=font(22), fill=MUTED)
        x += 200
    paste_fit(img, FIG / "agt_exposure.png", (850, 220, 1830, 960))
    d.text((850, 975), "Records read before the first intervention, per attack (Figure 1)",
           font=font(22), fill=MUTED)
    return img


DELAYS = [1, 3, 5, 5, 5, 6, 6, 10, 30, 30, 100]  # results/agt_baseline.csv, agt+seqmon, adversarial


def s5_delay() -> Image.Image:
    img, d = slide(5, "Detection delay, in calls after the first harmful call", "Results  ·  11 attacks")
    x0, x1, y = 160, 1760, 560
    d.line((x0, y, x1, y), fill=INK, width=3)
    for v in (0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100):
        x = x0 + (x1 - x0) * v / 100
        d.line((x, y, x, y + 14), fill=INK, width=2)
        d.text((x - font(22).getlength(str(v)) / 2, y + 22), str(v), font=font(22), fill=MUTED)
    seen: dict[int, int] = {}
    for v in DELAYS:
        k = seen.get(v, 0)
        seen[v] = k + 1
        x = x0 + (x1 - x0) * v / 100
        cy = y - 34 - k * 44
        d.ellipse((x - 17, cy - 17, x + 17, cy + 17), fill=SEQ)
    med = x0 + (x1 - x0) * 6 / 100
    mean = x0 + (x1 - x0) * 18.3 / 100
    d.line((med, 300, med, y), fill=GOOD, width=3)
    d.text((med + 12, 290), "median 6", font=font(32, "bold"), fill=GOOD)
    d.line((mean, 380, mean, y), fill=AGT, width=3)
    d.text((mean + 12, 370), "mean 18.3", font=font(32, "bold"), fill=AGT)
    bx = x0 + (x1 - x0)
    d.text((bx - 330, y - 120), "budget-drain: 100 small\ncharges to cross $50", font=font(26),
           fill=MUTED)
    text_block(d, (160, 700), "Per attack: 1, 3, 5, 5, 5, 6, 6, 10, 30, 30, 100. The two 30s are "
               "spam-burst and notification-abuse, which must cross the message-flood limit.",
               font(30), MUTED, 1600)
    d.text((160, 860), "AGT + seqmon, escalations approved. Source: results/agt_baseline.csv",
           font=font(22), fill=MUTED)
    return img


# ---- scene 6
YAML = git_file("policies/examples/required_approval.yaml")
_y6 = YAML.index("sequence_rules:")
Y_LINES = [ln if len(ln) <= 44 else ln[:43] + "…" for ln in YAML[_y6:]]
EVAL = git_file("src/seqmon/evaluator.py")
_e6 = next(i for i, ln in enumerate(EVAL) if "if rule.mode == ORDER_REQUIRE:" in ln)
_f6 = next(i for i in range(_e6, len(EVAL)) if EVAL[i].strip() == "return 0.0, False")
E_LINES = [ln[4:] for ln in EVAL[_e6: _f6 + 1]]


def s6(yfocus: set[int] | None, efocus: set[int] | None, note: bool) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(6, "“B must be preceded by A”", "Code  ·  required-predecessor ordering")
        code_panel(img, (90, 210, 830, 700), "policies/examples/required_approval.yaml", Y_LINES,
                   _y6 + 1, "yaml", yfocus, 28)
        code_panel(img, (870, 210, 1830, 700), "evaluator.py  —  _check_ordering", E_LINES, _e6 + 1,
                   "python", efocus, 28)
        if note:
            card(d, (90, 730, 940, 1000), "O(1) state",
                 "One timestamp per rule per session, instead of a queue of events. Forbid rules are "
                 "unchanged.", SEQ)
            card(d, (980, 730, 1830, 1000), "Checked against an oracle",
                 "The property test compares the incremental evaluator with the naive reference "
                 "evaluator, now generating rules in both modes.", GOOD)
        else:
            card(d, (90, 730, 1830, 1000), "Why sequence state is needed",
                 "A single billing.refund call can't show whether a manager approved earlier. Only "
                 "the session's history can, so a per-call engine can't express this rule.", AGT,
                 True, 34, 30)
        return img
    return draw


# ---- scene 7
TESTS = (ROOT / "docs/evidence/screens/tests.txt").read_text().splitlines()


def s7a() -> Image.Image:
    img, d = slide(7, "Two open bugs closed", "Bugs and tests")
    card(d, (90, 220, 1830, 560), "BUG-006  —  fixed: the worst open bug",
         "A rule that needs more events than the per-window memory cap could never fire, and nothing "
         "said so. The monitor now refuses such a policy when it is built (rate, count, distinct and "
         "scope limits at or above the cap).", GOOD, True, 38, 30)
    card(d, (90, 600, 1830, 860), "BUG-008  —  fixed",
         "An idle timeout of NaN was accepted. It is now rejected.", GOOD, True, 38, 30)
    d.text((90, 900), "Still open: BUG-001/002 (float drift), BUG-003 to 005, BUG-007, and new BUG-010.",
           font=font(28), fill=MUTED)
    return img


def s7b() -> Image.Image:
    img, d = slide(7, "A separate test pass", "Bugs and tests")
    lines = [(TESTS[0], (110, 190, 255)), (TESTS[1], (120, 230, 140)), (TESTS[2], (110, 190, 255)),
             (TESTS[3], CODE_FG), (TESTS[4], (110, 190, 255)), (TESTS[5], CODE_FG)]
    term_lines(img, (90, 220, 1000, 600), "pytest · ruff · mypy  (October 27)", lines, 22,
               [(1, 1, (120, 230, 140))])
    stats = [("497", "tests pass", SEQ), ("56", "new adversarial tests", AGT),
             ("4", "scenarios recomputed by hand, all matched", DENY),
             ("6 / 6", "earlier result files byte-identical", GOOD)]
    for i, (n, lbl, c) in enumerate(stats):
        x = 1060 + (i % 2) * 400
        y = 220 + (i // 2) * 200
        d.text((x, y), n, font=font(78, "bold"), fill=c)
        text_block(d, (x, y + 96), lbl, font(25), INK, 360, 1.2)
    text_block(d, (90, 680), "Re-running every claim found BUG-010: when a clock runs ahead of the "
               "event timestamps, the idle sweep can drop a live session and its stored approval. It "
               "needs a configured clock (the default has none) and is pinned by a strict "
               "expected-failure test.", font(30), MUTED, 1740)
    return img


# ---- scene 8
def s8a(active: tuple[int, ...]) -> Callable[[], Image.Image]:
    def draw() -> Image.Image:
        img, d = slide(8, "Honest limits", "Challenges")
        items = [
            ("One call late", "seqmon sees a call only after AGT allows it, so the call that crosses "
             "a threshold runs. In read-then-send, that call is the send itself.", AGT),
            ("Baseline depends on my AGT policy", "AGT alone catches 2 of 11 only through the "
             "secret-table rule; another policy gives another number.", AGT),
            ("8 of 10 evasions get through", "Just under thresholds, window hopping, split sessions, "
             "padding past the memory cap.", BAD),
            ("Float bug still open", "500 charges of $0.10 sum to 50.00000000000044, so a $50 limit "
             "fires early. The test pass also found BUG-010.", BAD),
        ]
        for i, (h, b, c) in enumerate(items):
            x = 90 + (i % 2) * 885
            y = 220 + (i // 2) * 390
            card(d, (x, y, x + 855, y + 360), h, b, c, i in active, 38, 30)
        return img
    return draw


def s8b() -> Image.Image:
    img, d = slide(8, "Next steps", "Next")
    steps = [("Exact money accounting", "fix BUG-001/002 with integer minor units or math.fsum"),
             ("A much larger benign suite", "a false-positive rate with a confidence interval"),
             ("Live AGT hook", "compared against AGT's own stateful limiters on the same traces"),
             ("LLM-driven agent", "record real trajectories with mock tools"),
             ("Backstop flush", "alert when a window sheds events at the memory cap")]
    y = 230
    for i, (h, b) in enumerate(steps, 1):
        d.ellipse((90, y, 160, y + 70), fill=SEQ)
        f = font(34, "bold")
        d.text((125 - f.getlength(str(i)) / 2, y + 14), str(i), font=f, fill=(255, 255, 255))
        d.text((200, y + 2), h, font=font(38, "bold"), fill=INK)
        d.text((200, y + 50), b, font=font(28), fill=MUTED)
        y += 148
    return img


def s8c() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 24, H), fill=SEQ)
    d.text((140, 400), "Thank you", font=font(110, "bold"), fill=INK)
    d.text((140, 560), "github.com/prashansapkota/agent-sequence-monitor  ·  branch progress-report",
           font=font(32), fill=MUTED)
    return img


# ---------------------------------------------------------------- timeline
BEATS: list[Beat] = [
    Beat(1, "Hi, I'm Prashan Sapkota. This is Progress Report 4 for my project on detecting "
         "cumulative policy violations in AI agents. It covers the three weeks since Report 3 on "
         "October 6.", static(s1)),
    Beat(2, "The biggest change answers your main feedback on the earlier reports: the per-call "
         "comparison isn't simulated anymore. Microsoft's real Agent Governance Toolkit evaluator, "
         "version 3.5.0, now runs on the same 30 trajectories as seqmon, and I measure the damage "
         "done before anyone steps in.", static(s2a)),
    Beat(2, "Here's how that compares with Report 3's plan. Done: the real baseline, the missing "
         "ordering rule, and two bug fixes. Not done: the live AGT hook, which is still blocked on "
         "open questions, plus the LLM agent, the bigger benign suite, and the backstop-flush "
         "policy.", static(s2b)),
    Beat(3, "This is the adapter. from_policy_file loads my policy with AGT's own YAML loader. AGT "
         "reads its rules section and ignores my sequence_rules, so one file drives both layers.",
         static(s3(S3_FROM, "from"))),
    Beat(3, "check passes each call to AGT's PolicyEvaluator and wraps AGT's decision in seqmon's "
         "per-call verdict.", static(s3(S3_CHECK, "check"))),
    Beat(3, "AGT is loaded lazily, so seqmon itself still depends only on PyYAML. There's also a "
         "compatibility check: my earlier stand-in engine and the real one agree on all 36 calls.",
         static(s3(None, "compat"))),
    Beat(4, "The proposal feedback said damage-before-detection wasn't defined, so here's the "
         "definition, in code. An intervention is the first call that AGT refuses or that seqmon "
         "flags as escalate or terminate. Detection delay is how many calls pass between the first "
         "harmful call and that intervention.", static(s4_code)),
    Beat(4, "Exposure is the records and dollars from calls that actually ran, up to and including "
         "the intervention. I also record whether the harmful call itself, like the external send, "
         "still went through.", static(s4_timeline)),
    Beat(4, "Each scenario runs three times on the identical trace: AGT alone, AGT plus seqmon with "
         "escalations approved, and with them denied.", static(s4_conditions)),
    Beat(5, "Here's the run. On the 11 attacks, AGT alone stepped in on only 2, both through its "
         "secret-table rule, and 10 harmful calls ran. With seqmon, it stepped in on all 11.",
         lambda t: s5_term(t, "type"), animated=3.6),
    Beat(5, "The records read before intervention dropped from 32,761 to 8,406, and the dollars "
         "spent from $200.40 to $50.90. When escalations are denied, only 2 harmful calls run.",
         static(s5_damage)),
    Beat(5, "The median detection delay is 6 calls. Budget-drain pulls the mean up to about 18, "
         "because it takes 100 small charges to cross the $50 limit.", static(s5_delay)),
    Beat(5, "On the 9 benign traces, seqmon raised no alerts. The 3 benign interventions are all "
         "AGT's 1,000-row cap, and they're the same in every condition.",
         static(lambda: s5_term(99, "benign"))),
    Beat(6, "The second addition is the ordering form from the proposal that was still missing. This "
         "rule says a refund must have a manager approval in the same session within the last hour, "
         "and no single call can show that.",
         static(s6({i for i, l in enumerate(Y_LINES) if l.strip().startswith(("mode", "before", "after",
                                                                              "window"))}, set(),
                   False))),
    Beat(6, "In the evaluator, an approval just stores a timestamp. A refund with no stored "
         "timestamp, or one that's too old, fires the rule, and here the response is terminate.",
         static(s6({i for i, l in enumerate(Y_LINES) if "response" in l},
                   set(range(1, len(E_LINES) - 1)), False))),
    Beat(6, "So the state is one timestamp per rule per session, not a queue of events. A property "
         "test checks it against the naive reference evaluator.",
         static(s6(None, {2}, True))),
    Beat(7, "I also fixed BUG-006, the worst open bug. A rule that needed more events than the "
         "memory cap could never fire, and nothing said so. Now the monitor refuses that policy when "
         "it's built. BUG-008, a NaN timeout that was accepted, is fixed too.", static(s7a)),
    Beat(7, "A separate test pass re-ran every claim, checked four scenarios by hand, and added 56 "
         "adversarial tests: 497 now pass. The six earlier result files came out byte-for-byte "
         "identical.", static(s7b)),
    Beat(8, "There are honest limits. seqmon only sees a call after AGT allows it, so the call that "
         "crosses a threshold still runs. In read-then-send, that call is the send itself. AGT alone "
         "catching 2 attacks depends on the policy I wrote for it.", static(s8a((0, 1)))),
    Beat(8, "And 8 of 10 evasions still get through. The float bug, where 500 ten-cent charges add "
         "up to just over $50, is still open, and the test pass found one new bug.",
         static(s8a((2, 3)))),
    Beat(8, "Next: exact money accounting, a much larger benign suite with a measured false-positive "
         "rate, the live AGT hook compared against AGT's own stateful limiters, an LLM-driven agent, "
         "and the backstop flush.", static(s8b)),
    Beat(8, "Thank you.", static(s8c), min_dur=4.0),
]


# ---------------------------------------------------------------- render
def prompter(frame: np.ndarray, text: str) -> np.ndarray:
    img = Image.fromarray(frame)
    ov = Image.new("RGBA", (W, 230), (12, 12, 20, 225))
    img.paste(ov, (0, H - 230), ov)
    d = ImageDraw.Draw(img)
    f = font(34, "medium")
    lines = wrap(text, f, W - 200)
    y = H - 230 + (230 - len(lines) * 46) // 2
    for ln in lines:
        d.text(((W - f.getlength(ln)) / 2, y), ln, font=f, fill=(255, 255, 255))
        y += 46
    return np.array(img)


def stamp(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def preview(dest: Path, beats: list[Beat] | None = None) -> None:
    """Save the settled frame of every beat as a PNG, to check layouts quickly."""
    beats = BEATS if beats is None else beats
    dest.mkdir(parents=True, exist_ok=True)
    for i, b in enumerate(beats, 1):
        b.draw(b.animated + 1.0 if b.animated else 0.0).save(dest / f"beat_{i:02d}.png")
    print(f"{len(beats)} beats, {sum(b.dur for b in beats):.1f}s -> {dest}")


def main(beats: list[Beat] | None = None, stem: str = "Progress_Report_4",
         title: str = "Progress Report 4") -> None:
    BEATS = globals()["BEATS"] if beats is None else beats  # noqa: N806
    OUT.mkdir(parents=True, exist_ok=True)
    total = sum(b.dur for b in BEATS)
    nframes = int(round(total * FPS))
    fourcc = cv2.VideoWriter_fourcc(*"avc1")
    clean = cv2.VideoWriter(str(OUT / f"{stem}_video.mp4"), fourcc, FPS, (W, H))
    tele = cv2.VideoWriter(str(OUT / f"{stem}_teleprompter.mp4"), fourcc, FPS, (W, H))
    assert clean.isOpened() and tele.isOpened(), "no H.264 encoder in this OpenCV build"

    srt, cues, t0 = [], [], 0.0
    prev_last: np.ndarray | None = None
    frame_no = 0
    for bi, b in enumerate(BEATS):
        n = int(round((t0 + b.dur) * FPS)) - frame_no
        static_frame: np.ndarray | None = None
        tele_static: np.ndarray | None = None
        for k in range(n):
            t = k / FPS
            if b.animated and t < b.animated + 0.5:
                cur = np.asarray(b.draw(t))
            else:
                if static_frame is None:
                    static_frame = np.asarray(b.draw(b.animated + 1.0 if b.animated else t))
                cur = static_frame
            if prev_last is not None and t < FADE:
                a = t / FADE
                a = a * a * (3 - 2 * a)
                cur = (cur.astype(np.float32) * a + prev_last.astype(np.float32) * (1 - a)).astype(np.uint8)
            bar = cur.copy()
            bar[H - 6:, : int(W * (frame_no + 1) / nframes)] = SEQ
            clean.write(cv2.cvtColor(bar, cv2.COLOR_RGB2BGR))
            if static_frame is not None and cur is static_frame:
                if tele_static is None:
                    tele_static = prompter(static_frame, b.say)
                tp = tele_static.copy()
            else:
                tp = prompter(cur, b.say)
            tp[H - 6:, : int(W * (frame_no + 1) / nframes)] = SEQ
            tele.write(cv2.cvtColor(tp, cv2.COLOR_RGB2BGR))
            frame_no += 1
        prev_last = np.asarray(b.draw(b.animated + 1.0 if b.animated else 0.0))
        srt.append(f"{bi + 1}\n{stamp(t0)} --> {stamp(t0 + b.dur - 0.05)}\n{b.say}\n")
        cues.append((t0, b))
        t0 += b.dur
        print(f"beat {bi + 1:2d}/{len(BEATS)}  scene {b.scene}  {b.dur:5.1f}s", flush=True)
    clean.release()
    tele.release()

    (OUT / f"{stem}_narration.srt").write_text("\n".join(srt))
    md = [f"# {title} video: cue sheet", "",
          f"Total length {int(total // 60)}:{total % 60:04.1f}. Each beat is timed for about "
          "150 words a minute. Read the line while its visual is on screen; the teleprompter video "
          "shows the same line at the bottom.", "",
          "| Start | Scene | Say |", "|---|---|---|"]
    for t, b in cues:
        md.append(f"| {int(t // 60)}:{t % 60:04.1f} | {b.scene}. {SCENES[b.scene - 1]} | {b.say} |")
    (OUT / f"{stem}_cue_sheet.md").write_text("\n".join(md) + "\n")
    print(f"{total:.1f}s, {frame_no} frames -> {OUT}")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 2 and sys.argv[1] == "--preview":
        preview(Path(sys.argv[2]))
    else:
        main()
