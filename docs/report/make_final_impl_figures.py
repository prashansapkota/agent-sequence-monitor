"""Implementation pictures for the final report.

- figures/final/architecture.png: the live path through AGT's real
  CompositeInterceptor with the final additions (result-size bounds and
  clamping before the call, withholding after it, per-session and shared
  per-principal state).
- figures/final/code/*.png: excerpts cut from the source at run time, with
  their real line numbers (helpers from make_implementation_figures.py).

Usage: /opt/anaconda3/bin/python docs/report/make_final_impl_figures.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
from pygments import highlight  # noqa: E402
from pygments.formatters import ImageFormatter  # noqa: E402
from pygments.lexers import PythonLexer, YamlLexer  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_implementation_figures import (  # noqa: E402
    AGT_BG,
    AGT_C,
    BAD_BG,
    LINE,
    MUTED,
    NEUTRAL_BG,
    ROOT,
    SEQ_BG,
    SEQ_C,
    _arrow,
    _box,
    _window,
    excerpt,
)

OUT = ROOT / "docs" / "report" / "figures" / "final"

EXCERPTS = [
    ("bounds", "src/seqmon/adapters/agt_live.py", PythonLexer,
     "        modified: dict[str, Any] | None = None",
     "            pre = self.monitor.precheck(event, declared)"),
    ("shared_state", "src/seqmon/evaluator.py", PythonLexer,
     "            if rule.filtered and not rule.matches_context(event.resource, event.agent_id):",
     "                st, ev = self._shared_state(rule.key, event, phase, reading, shared)"),
    ("refined_yaml", "policies/refined.yaml", YamlLexer,
     "- name: read-then-exfiltrate-24h",
     "    to an unapproved destination."),
    ("cross_session_test", "tests/test_final_features.py", PythonLexer,
     "def test_principal_key_correlates_sessions_and_alerts_each_session() -> None:",
     "    assert fired(m, ev(\"q\", \"z\", 5, \"t\", 40, principal=\"Q\")) == []   "
     "# other principal"),
    ("clamp_test", "tests/test_final_features.py", PythonLexer,
     "def test_bound_clamp_rewrites_the_limit_to_the_headroom() -> None:",
     "    assert not res.allowed"),
]


def code_images() -> list[Path]:
    (OUT / "code").mkdir(parents=True, exist_ok=True)
    out = []
    for name, rel, lexer, start, end in EXCERPTS:
        first, text = excerpt(rel, start, end)
        png = highlight(text, lexer(), ImageFormatter(
            font_name="Menlo", font_size=22, style="one-dark", line_numbers=True,
            line_number_start=first, line_number_bg="#21252b", line_number_fg="#6b7280",
            line_pad=6, image_pad=24, line_number_pad=22, line_number_separator=False))
        last = first + text.count("\n") - 1
        path = OUT / "code" / f"{name}.png"
        _window(png, f"{rel}  (lines {first}-{last})").save(path)
        out.append(path)
    return out


def architecture() -> Path:
    fig, ax = plt.subplots(figsize=(11, 5.4), dpi=200)
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 5.4)
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((1.95, 2.25), 4.88, 2.75,
                                boxstyle="round,pad=0.02,rounding_size=0.15",
                                fc="none", ec=AGT_C, lw=1.4, ls=(0, (4, 3))))
    ax.text(2.1, 4.78, "AGT v3.5.0 CompositeInterceptor (real AGT code)", fontsize=8.5,
            color=AGT_C, weight="bold", va="center")
    y, h = 2.5, 2.0
    _box(ax, 0.05, 2.95, 1.35, 1.1, "LLM agent\nproposes a\ntool call", NEUTRAL_BG, LINE)
    _box(ax, 2.15, y, 1.85, h,
         "1. AGT per-call\nPolicyEvaluator\n\nis this call\nOK on its own?", AGT_BG, AGT_C)
    _box(ax, 4.75, y, 1.95, h,
         "2. SeqmonInterceptor\n.intercept()\n\nprecheck, assuming\nthe query returns\nits whole LIMIT;\n"
         "clamp LIMIT to\nremaining budget", SEQ_BG, SEQ_C, size=8.6)
    _box(ax, 7.6, 2.95, 1.15, 1.1, "Tool\nruns", NEUTRAL_BG, LINE, weight="bold")
    _box(ax, 9.35, y, 1.6, h,
         "3. .complete()\n\nreal rows / cost\ncommitted; if the\nsession ends, the\nresult is WITHHELD",
         SEQ_BG, SEQ_C, size=8.6)
    mid = 3.5
    _arrow(ax, (1.4, mid), (2.15, mid), text="request", dy=0.1)
    _arrow(ax, (4.0, mid), (4.75, mid), text="allowed", dy=0.1)
    _arrow(ax, (6.7, mid), (7.6, mid), text="allowed /\nclamped", dx=0.15, dy=0.1)
    _arrow(ax, (8.75, mid), (9.35, mid), text="result", dy=0.1)
    _box(ax, 2.15, 0.2, 4.55, 1.2,
         "REFUSED before the tool runs\nTERMINATE rule, denied ESCALATE,\n"
         "or no budget left for the query's LIMIT", BAD_BG, "#e34948", size=8.3)
    _arrow(ax, (3.07, y), (3.07, 1.4), color="#e34948")
    ax.text(3.15, 1.85, "deny", fontsize=8, color=MUTED, va="center")
    _arrow(ax, (5.72, y), (5.72, 1.4), color="#e34948")
    ax.text(5.8, 1.85, "rule breach", fontsize=8, color=MUTED, va="center")
    _box(ax, 7.6, 0.2, 3.35, 1.2,
         "seqmon state\nper session  +  shared per principal /\nagent (cross-session rules)",
         SEQ_BG, SEQ_C, size=8.3)
    _arrow(ax, (6.45, y), (7.9, 1.4), color=SEQ_C, style="<|-|>", ls="--")
    ax.text(7.2, 2.15, "precheck reads;\non_call_start commits", fontsize=8, color=MUTED,
            ha="left", va="center")
    _arrow(ax, (10.15, y), (10.15, 1.4), color=SEQ_C)
    ax.text(10.23, 1.85, "on_call_end", fontsize=8, color=MUTED, va="center")
    fig.tight_layout()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "architecture.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


if __name__ == "__main__":
    print(architecture())
    for p in code_images():
        print(p)
