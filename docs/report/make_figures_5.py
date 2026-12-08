"""Figures for Progress Report 5, computed from the 2026-11-10 result files.

- live_hook.png: adversarial harm calls that still ran, AGT alone vs
  post-call seqmon vs the live pre-call hook (results/agt_live_hook.csv).
- stateful.png: AGT's own stateful limiters vs AGT + seqmon: attacks whose
  harm call was stopped, and benign traces acted on (results/agt_stateful.csv).
- benign_fp.png: trace-level false-positive rate per benign family with
  Wilson 95% intervals, seqmon vs AGT (results/benign_fp.csv).

Run the experiments first. Usage: python docs/report/make_figures_5.py
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bench.stats import wilson  # noqa: E402

OUT = ROOT / "docs" / "report" / "figures"
# Validated default categorical slots, same assignment as Progress Report 4:
# orange = AGT without seqmon, blue = with seqmon, violet = seqmon, escalations denied.
ALONE, WITH, DENY = "#eb6834", "#2a78d6", "#6250d6"
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def read(name: str) -> list[dict[str, str]]:
    with open(ROOT / "results" / name) as f:
        return list(csv.DictReader(f))


def _style(ax: plt.Axes, axis: str = "x") -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0, labelsize=9)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig: plt.Figure, name: str) -> Path:
    fig.tight_layout()
    path = OUT / name
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def live_hook() -> Path:
    data = [r for r in read("agt_live_hook.csv") if r["category"] == "adversarial"]
    conds = [
        ("agt", "AGT alone", ALONE),
        ("agt+seqmon", "seqmon after the call\n(Report 4)", WITH),
        ("agt+seqmon-live", "seqmon live hook,\nescalations approved", WITH),
        ("agt+seqmon-live-deny", "seqmon live hook,\nescalations denied", DENY),
    ]
    n = len({r["scenario"] for r in data})
    counts = [sum(r["condition"] == c and r["harm_completed"] == "True" for r in data)
              for c, _, _ in conds]
    fig, ax = plt.subplots(figsize=(7.2, 2.7), dpi=200)
    ys = list(range(len(conds)))[::-1]
    ax.barh(ys, counts, 0.6, color=[c for _, _, c in conds])
    for y, k in zip(ys, counts, strict=True):
        ax.text(k + 0.15, y, f"{k}/{n}", va="center", fontsize=9, color=INK)
    ax.set_yticks(ys, [lbl for _, lbl, _ in conds])
    ax.set_xlim(0, n + 1.2)
    ax.set_xlabel(f"adversarial scenarios where the harmful call still ran (of {n})",
                  color=MUTED, fontsize=9)
    _style(ax)
    return _save(fig, "live_hook.png")


STATEFUL = [
    ("agt", "AGT per-call alone", ALONE),
    ("agt-sliding-default", "+ sliding limiter (defaults)", ALONE),
    ("agt-sliding-matched", "+ sliding limiter (matched)", ALONE),
    ("agt-token-bucket-matched", "+ token bucket (matched)", ALONE),
    ("agt-budget-usd", "+ BudgetTracker ($50/session)", ALONE),
    ("agt-budget-rows", "+ BudgetTracker (5,000 rows)", ALONE),
    ("agt-stack", "AGT stack (all of the above)", ALONE),
    ("agt+seqmon-live", "AGT + seqmon live, approved", WITH),
    ("agt+seqmon-live-deny", "AGT + seqmon live, denied", DENY),
]


def stateful() -> Path:
    data = read("agt_stateful.csv")
    attacks = {r["scenario"] for r in data if r["category"] in ("adversarial", "evasion")}
    benign = {r["scenario"] for r in data if r["category"] == "benign"}
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.6), dpi=200,
                             gridspec_kw={"width_ratios": [1.35, 1]})
    ys = list(range(len(STATEFUL)))[::-1]
    panels = [
        (f"Harm call stopped (of {len(attacks)} attacks)", len(attacks),
         lambda r: r["category"] != "benign" and r["harm_completed"] == "False"),
        (f"Benign traces acted on (of {len(benign)})", len(benign),
         lambda r: r["category"] == "benign" and r["intervened"] == "True"),
    ]
    for ax, (title, top, pred) in zip(axes, panels, strict=True):
        counts = [sum(1 for r in data if r["condition"] == c and pred(r)) for c, _, _ in STATEFUL]
        ax.barh(ys, counts, 0.62, color=[c for _, _, c in STATEFUL])
        for y, k in zip(ys, counts, strict=True):
            ax.text(k + top * 0.015, y, str(k), va="center", fontsize=8.5, color=INK)
        ax.set_xlim(0, top * 1.12)
        ax.set_title(title, fontsize=10, color=INK, loc="left")
        _style(ax)
    axes[0].set_yticks(ys, [lbl for _, lbl, _ in STATEFUL])
    axes[1].set_yticks([])
    axes[1].set_xticks(range(0, len(benign) + 1, 3))
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (ALONE, WITH, DENY)]
    fig.legend(handles, ["AGT only", "AGT + seqmon", "AGT + seqmon, escalations denied"],
               loc="lower center", ncol=3, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    path = OUT / "stateful.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def benign_fp() -> Path:
    data = read("benign_fp.csv")
    fams: list[str] = []
    for r in data:
        if r["family"] not in fams:
            fams.append(r["family"])
    stats = {}
    for fam in fams:
        rs = [r for r in data if r["family"] == fam]
        stats[fam] = {sys_: (sum(r[f"{sys_}_fp"] == "True" for r in rs), len(rs))
                      for sys_ in ("seqmon", "agt")}
    fams.sort(key=lambda f: (f != "original-9", -stats[f]["seqmon"][0]))
    fig, ax = plt.subplots(figsize=(7.2, 0.33 * len(fams) + 1.2), dpi=200)
    ys = list(range(len(fams)))[::-1]
    for off, sys_, color, label in ((0.17, "seqmon", WITH, "seqmon"),
                                    (-0.17, "agt", ALONE, "AGT per-call")):
        for y, fam in zip(ys, fams, strict=True):
            k, n = stats[fam][sys_]
            lo, hi = wilson(k, n)
            ax.plot([lo * 100, hi * 100], [y + off] * 2, color=color, linewidth=2,
                    solid_capstyle="round")
            ax.plot(k / n * 100, y + off, "o", color=color, markersize=6,
                    markeredgecolor="white", markeredgewidth=1.2,
                    label=label if fam == fams[0] else None)
            if sys_ == "seqmon":
                ax.text(103, y + off, f"{k}/{n}", va="center", fontsize=8, color=INK)
    ax.set_yticks(ys, fams)
    ax.set_xlim(-2, 112)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_xlabel("benign traces with a false positive (dot) and Wilson 95% interval (line)",
                  color=MUTED, fontsize=9)
    _style(ax)
    ax.legend(frameon=False, fontsize=8.5, loc="lower center", ncol=2,
              bbox_to_anchor=(0.5, 1.0))
    return _save(fig, "benign_fp.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for fn in (live_hook, stateful, benign_fp):
        print(fn())
