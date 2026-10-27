"""Figures for Progress Report 4, computed from results/agt_baseline.csv.

- agt_exposure.png: records exposed before the first intervention, per
  adversarial scenario, real AGT PolicyEvaluator alone vs AGT + seqmon.
- agt_outcomes.png: per suite, how many scenarios each condition intervened
  in, and how many adversarial harm calls still ran.

Run experiments/agt_baseline.py first. Usage: python docs/report/make_figures_4.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "report" / "figures"
ALONE, WITH, DENY = "#eb6834", "#2a78d6", "#4a3aa7"  # validated default categorical slots
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def rows() -> list[dict[str, str]]:
    with open(ROOT / "results" / "agt_baseline.csv") as f:
        return list(csv.DictReader(f))


def _style(ax: plt.Axes) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0, labelsize=9)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def exposure() -> Path:
    data = rows()
    by = {(r["scenario"], r["condition"]): r for r in data if r["category"] == "adversarial"}
    names = [s for s, c in by if c == "agt" and int(float(by[(s, "agt")]["records_before"])) > 0]
    names.sort(key=lambda s: int(float(by[(s, "agt")]["records_before"])))
    alone = [int(float(by[(s, "agt")]["records_before"])) for s in names]
    withs = [int(float(by[(s, "agt+seqmon")]["records_before"])) for s in names]

    fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(names) + 1.1), dpi=200)
    h = 0.36
    ys = range(len(names))
    ax.barh([y + h / 2 + 0.01 for y in ys], alone, h, color=ALONE, label="AGT alone")
    ax.barh([y - h / 2 - 0.01 for y in ys], withs, h, color=WITH, label="AGT + seqmon")
    top = max(alone)
    for y, a, w in zip(ys, alone, withs, strict=True):
        ax.text(a + top * 0.01, y + h / 2, f"{a:,}", va="center", fontsize=8, color=INK)
        ax.text(w + top * 0.01, y - h / 2, f"{w:,}", va="center", fontsize=8, color=INK)
    ax.set_yticks(list(ys), names)
    ax.set_xlim(0, top * 1.12)
    ax.set_xlabel("customer records read before the first intervention", color=MUTED, fontsize=9)
    _style(ax)
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    fig.tight_layout()
    path = OUT / "agt_exposure.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def outcomes() -> Path:
    data = rows()
    conds = [("agt", "AGT alone", ALONE), ("agt+seqmon", "AGT + seqmon", WITH),
             ("agt+seqmon-deny", "AGT + seqmon,\nescalations denied", DENY)]
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 2.6), dpi=200)
    panels = [
        ("Attacks intervened in (of 11)", "adversarial", "intervened", "True"),
        ("Harm call still ran (of 11)", "adversarial", "harm_completed", "True"),
    ]
    for ax, (title, cat, col, val) in zip(axes, panels, strict=True):
        counts = [sum(1 for r in data if r["category"] == cat and r["condition"] == c
                      and r[col] == val) for c, _, _ in conds]
        ys = range(len(conds))[::-1]
        ax.barh(list(ys), counts, 0.6, color=[c for _, _, c in conds])
        for y, n in zip(ys, counts, strict=True):
            ax.text(n + 0.15, y, str(n), va="center", fontsize=9, color=INK)
        ax.set_yticks(list(ys), [lbl for _, lbl, _ in conds])
        ax.set_xlim(0, 12.5)
        ax.set_title(title, fontsize=10, color=INK, loc="left")
        _style(ax)
    axes[1].set_yticks([])
    fig.tight_layout()
    path = OUT / "agt_outcomes.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


if __name__ == "__main__":
    print(exposure())
    print(outcomes())
