"""Implementation pictures for Progress Report 5.

- figures/live_hook_architecture.png: where seqmon sits in AGT's real
  interceptor chain and what happens before and after a tool runs.
- figures/code/*.png: syntax-highlighted excerpts cut from the source files
  at run time (by start/end markers, with the real line numbers), so the
  pictures always show the code as it is in the repository.

Usage: .venv/bin/python docs/report/make_implementation_figures.py
"""

from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from pygments import highlight  # noqa: E402
from pygments.formatters import ImageFormatter  # noqa: E402
from pygments.lexers import PythonLexer  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "docs" / "report" / "figures"
AGT_C, SEQ_C, INK, MUTED, LINE = "#eb6834", "#2a78d6", "#0b0b0b", "#52514e", "#8a8984"
AGT_BG, SEQ_BG, NEUTRAL_BG, BAD_BG = "#fdeee6", "#e7f0fb", "#f4f4f2", "#fbe9e9"

# (output name, source file, start marker, end marker) -- inclusive, first match.
EXCERPTS = [
    ("intercept", "src/seqmon/adapters/agt_live.py",
     "    def _intercept(self, request: Any) -> Any:",
     "        return self._result(True, None, audit)"),
    ("sum_window", "src/seqmon/state.py",
     "    def _coalesce(self, event: ToolCallEvent) -> None:",
     "                self._coalesce(events.popleft())"),
    ("tests", "tests/test_precheck_and_phases.py",
     "def test_split_commit_equals_one_shot(policy, events, repeat):",
     "    assert snapshot(one) == snapshot(two)"),
    ("live_test", "tests/test_agt_live.py",
     "def test_ordering_harm_call_is_refused_before_it_runs() -> None:",
     "    assert call(h, \"chat.send\", session=\"other\")[0]    # other sessions unaffected"),
]


def excerpt(rel: str, start: str, end: str) -> tuple[int, str]:
    lines = (ROOT / rel).read_text().splitlines()
    i = next(k for k, ln in enumerate(lines) if ln == start)
    j = next(k for k in range(i, len(lines)) if lines[k] == end)
    block = lines[i: j + 1]
    indent = min(len(ln) - len(ln.lstrip()) for ln in block if ln.strip())
    return i + 1, "\n".join(ln[indent:] for ln in block) + "\n"


def _window(png: bytes, title: str) -> Image.Image:
    """Put an editor-style title bar (traffic lights + file name) on a code image."""
    code = Image.open(io.BytesIO(png)).convert("RGB")
    bar = 54
    out = Image.new("RGB", (code.width, code.height + bar), "#3a3f4b")
    out.paste(code, (0, bar))
    d = ImageDraw.Draw(out)
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        d.ellipse((22 + i * 32, 17, 42 + i * 32, 37), fill=c)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 20)
    except OSError:
        font = ImageFont.load_default()
    d.text((130, 15), title, fill="#d7dae0", font=font)
    return out


def code_images() -> list[Path]:
    out = []
    (FIG / "code").mkdir(parents=True, exist_ok=True)
    for name, rel, start, end in EXCERPTS:
        first, text = excerpt(rel, start, end)
        png = highlight(text, PythonLexer(), ImageFormatter(
            font_name="Menlo", font_size=22, style="one-dark", line_numbers=True,
            line_number_start=first, line_number_bg="#21252b", line_number_fg="#6b7280",
            line_pad=6, image_pad=24, line_number_pad=22, line_number_separator=False))
        last = first + text.count("\n") - 1
        path = FIG / "code" / f"{name}.png"
        _window(png, f"{rel}  (lines {first}-{last})").save(path)
        out.append(path)
    return out


def _box(ax, x, y, w, h, text, fc, ec, size=9.5, weight="normal", color=INK):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                fc=fc, ec=ec, lw=1.4))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size,
            color=color, weight=weight, linespacing=1.35)


def _arrow(ax, a, b, color=LINE, text=None, dx=0.0, dy=0.12, style="-|>", ls="-"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle=style, mutation_scale=12, color=color,
                                 lw=1.3, linestyle=ls, shrinkA=2, shrinkB=2))
    if text:
        ax.text((a[0] + b[0]) / 2 + dx, (a[1] + b[1]) / 2 + dy, text, ha="center",
                va="bottom", fontsize=8, color=MUTED)


def architecture() -> Path:
    fig, ax = plt.subplots(figsize=(11, 5.0), dpi=200)
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 5.0)
    ax.axis("off")

    # AGT's real CompositeInterceptor frame
    ax.add_patch(FancyBboxPatch((1.95, 2.0), 4.88, 2.6,
                                boxstyle="round,pad=0.02,rounding_size=0.15",
                                fc="none", ec=AGT_C, lw=1.4, ls=(0, (4, 3))))
    ax.text(2.1, 4.38, "AGT v3.5.0 CompositeInterceptor (real AGT code)", fontsize=8.5,
            color=AGT_C, weight="bold", va="center")

    y, h = 2.35, 1.7
    _box(ax, 0.05, 2.65, 1.35, 1.1, "Agent\nproposes a\ntool call", NEUTRAL_BG, LINE)
    _box(ax, 2.15, y, 1.85, h,
         "1. AGT per-call\nPolicyEvaluator\n\nis this call\nOK on its own?", AGT_BG, AGT_C)
    _box(ax, 4.75, y, 1.95, h,
         "2. SeqmonInterceptor\n.intercept()\n\nprecheck(): would\nthis call break a\n"
         "sequence rule?", SEQ_BG, SEQ_C)
    _box(ax, 7.6, 2.65, 1.15, 1.1, "Tool\nruns", NEUTRAL_BG, LINE, weight="bold")
    _box(ax, 9.35, y, 1.6, h,
         "3. .complete()\n\nreal rows / cost\nadded to the\nsum rules", SEQ_BG, SEQ_C)

    mid = 3.2
    _arrow(ax, (1.4, mid), (2.15, mid), text="request", dy=0.1)
    _arrow(ax, (4.0, mid), (4.75, mid), text="allowed", dy=0.1)
    _arrow(ax, (6.7, mid), (7.6, mid), text="allowed", dx=0.15, dy=0.1)
    _arrow(ax, (8.75, mid), (9.35, mid), text="result", dy=0.1)

    # refusals
    _box(ax, 2.15, 0.2, 4.55, 1.05,
         "REFUSED before the tool runs\n(AGT ToolCallResult allowed=False)\n"
         "TERMINATE rule, or an ESCALATE the approver denies",
         BAD_BG, "#e34948", size=8.3)
    _arrow(ax, (3.07, y), (3.07, 1.25), color="#e34948")
    ax.text(3.15, 1.62, "deny", fontsize=8, color=MUTED, va="center")
    _arrow(ax, (5.72, y), (5.72, 1.25), color="#e34948")
    ax.text(5.8, 1.62, "rule breach", fontsize=8, color=MUTED, va="center")

    # state store
    _box(ax, 7.6, 0.2, 3.35, 1.05,
         "SequenceMonitor state (per session)\nwindows, running sums,\nordering marks",
         SEQ_BG, SEQ_C, size=8.3)
    _arrow(ax, (6.45, y), (7.9, 1.25), color=SEQ_C, style="<|-|>", ls="--")
    ax.text(7.25, 1.95, "precheck reads;\non_call_start commits", fontsize=8, color=MUTED,
            ha="left", va="center")
    _arrow(ax, (10.15, y), (10.15, 1.25), color=SEQ_C)
    ax.text(10.23, 1.62, "on_call_end", fontsize=8, color=MUTED, va="center")

    fig.tight_layout()
    path = FIG / "live_hook_architecture.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


if __name__ == "__main__":
    print(architecture())
    for p in code_images():
        print(p)
