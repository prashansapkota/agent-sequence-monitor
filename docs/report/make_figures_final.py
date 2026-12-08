"""Figures for the final report, read from results/*.csv only.

    /opt/anaconda3/bin/python docs/report/make_figures_final.py

Palette: the validated reference categorical order (slots 1-6 pass the CVD
and normal-vision checks; contrast is relieved by direct labels and by the
tables in the report). Colour follows the system, in every figure:
seqmon v2 = slot 1 blue, seqmon v1 = slot 2 orange, AGT per-call = slot 3
aqua, AGT stack = slot 4 yellow, AGT stack (v2 numbers) = slot 5 magenta,
seqmon v2 + bounds = slot 6 violet.
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results"
OUT = ROOT / "docs" / "report" / "figures" / "final"

BLUE, ORANGE, AQUA, YELLOW, MAGENTA, VIOLET = (
    "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2")
INK, INK2, GRID = "#1a1a1a", "#5c5c5c", "#e4e3df"
COLOR = {"seqmon v2": BLUE, "seqmon v1": ORANGE, "AGT per-call": AQUA, "AGT stack": YELLOW,
         "AGT stack (v2 numbers)": MAGENTA, "seqmon v2 + bounds": VIOLET}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9.5, "axes.edgecolor": INK2,
    "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2, "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 200,
    "axes.titlesize": 10.5, "axes.titleweight": "bold", "axes.titlecolor": INK,
    "legend.frameon": False,
})


def read(name: str) -> list[dict[str, str]]:
    p = RES / name
    if not p.exists():
        return []
    with p.open() as f:
        return list(csv.DictReader(f))


def grid(ax, axis: str = "x") -> None:
    ax.grid(axis=axis, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)


def save(fig, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", (OUT / name).relative_to(ROOT))


# ---------------------------------------------------------------- 1. FP per family

def fp_by_family() -> None:
    rows = [r for r in read("refinement_benign.csv") if r["set"].startswith("held-out B")]
    if not rows:
        return
    fams = list(dict.fromkeys(r["family"] for r in rows))
    rate = {(f, p): 100 * sum(r["fp"] == "True" for r in rows
                              if r["family"] == f and r["policy"] == p)
            / sum(1 for r in rows if r["family"] == f and r["policy"] == p)
            for f in fams for p in ("v1", "v2")}
    fams.sort(key=lambda f: rate[(f, "v1")])
    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    h = 0.38
    for i, f in enumerate(fams):
        for j, (p, c, lab) in enumerate((("v1", ORANGE, "seqmon v1"), ("v2", BLUE, "seqmon v2"))):
            y = i + (h / 2 + 0.02 if j == 0 else -h / 2 - 0.02)
            v = rate[(f, p)]
            ax.barh(y, v, height=h, color=c, label=lab if i == 0 else None)
            ax.text(v + 1, y, f"{v:.0f}%", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(fams)), fams)
    ax.set_xlim(0, 112)
    ax.set_xlabel("Benign traces with any alert (%), 50 held-out traces per family")
    ax.set_title("False positives per workload family: v1 vs refined v2", loc="left")
    grid(ax)
    ax.legend(loc="lower right")
    save(fig, "fp_by_family.png")


# ---------------------------------------------------------------- 2. trade-off

def tradeoff() -> None:
    ben = {r["condition"]: r for r in read("agt_stateful_benign_summary.csv")
           if r["set"].startswith("held-out")}
    att = {r["condition"]: r for r in read("final_comparison_summary.csv")
           if r["suite"] == "all attacks"}
    if not ben or not att:
        return
    pts = [("AGT per-call", "agt", "agt"), ("AGT stack", "agt-stack", "agt-stack"),
           ("AGT stack (v2 numbers)", "agt-stack-v2", "agt-stack-v2"),
           ("seqmon v1", "agt+seqmon-live-deny", "agt+seqmon-live-deny"),
           ("seqmon v2", "agt+seqmon-v2-live-deny", "agt+seqmon-v2-live-deny")]
    fig, ax = plt.subplots(figsize=(6.6, 4.0))
    offs = {"AGT per-call": (8, 8), "AGT stack": (10, -22), "AGT stack (v2 numbers)": (-10, -24),
            "seqmon v1": (-10, 10), "seqmon v2": (10, 8)}
    for lab, bk, ak in pts:
        b, a = ben[bk], att[ak]
        x = 100 * float(b["rate"])
        lo, hi = 100 * float(b["wilson95_low"]), 100 * float(b["wilson95_high"])
        y = int(a["harm_call_stopped"])
        ax.errorbar(x, y, xerr=[[x - lo], [hi - x]], fmt="o", ms=8, color=COLOR[lab],
                    mec="white", mew=2, ecolor=COLOR[lab], elinewidth=1.5, capsize=3,
                    label=lab)
        dx, dy = offs[lab]
        ax.annotate(f"{lab}\n{x:.1f}% FP, {y}/32 stopped", (x, y), xytext=(dx, dy),
                    textcoords="offset points", fontsize=8, color=INK,
                    ha="right" if dx < 0 else "left")
    ax.set_xlim(-3, 55)
    ax.set_ylim(0, 22)
    ax.set_xlabel("Benign false-positive rate, 600 held-out traces (%; bars = Wilson 95% CI)")
    ax.set_ylabel("Attack harm calls stopped (of 32)")
    ax.set_title("Protection vs false-positive cost, identical trajectories, real AGT",
                 loc="left")
    ax.yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(4))
    grid(ax, "both")
    ax.legend(loc="lower right", fontsize=8)
    save(fig, "tradeoff.png")


# ---------------------------------------------------------------- 3. residual bounds

def residual() -> None:
    rows = [r for r in read("residual_bounds.csv") if r["v1"][0].isdigit()]
    if not rows:
        return
    def num(s: str) -> float:
        return float(s.replace(",", ""))
    fig, ax = plt.subplots(figsize=(6.6, 3.4))
    h = 0.38
    labels = [r["harm"] for r in rows]
    for i, r in enumerate(rows):
        for j, (k, c, lab) in enumerate((("v1", ORANGE, "seqmon v1"), ("v2", BLUE, "seqmon v2"))):
            y = i + (-h / 2 - 0.02 if j == 0 else h / 2 + 0.02)
            v = num(r[k])
            ax.barh(y, v, height=h, color=c, label=lab if i == 0 else None)
            ax.text(v * 1.15, y, f"{v:,.0f}", va="center", fontsize=8, color=INK)
    ax.set_xscale("log")
    ax.set_xlim(1, 1e6)
    ax.set_yticks(range(len(labels)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("Most a policy-aware attacker can do with no alert (per day; log scale)")
    ax.set_title("Residual risk: what still gets through, by harm type", loc="left")
    grid(ax)
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 0.0))
    save(fig, "residual_bounds.png")


# ---------------------------------------------------------------- 4. pre-call bounds

def precall() -> None:
    rows = read("precall_bounds_summary.csv")
    if not rows:
        return
    conds = [r["condition"] for r in rows]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.8, 2.8))
    over = [float(r["overshoot_rows"]) for r in rows]
    fp = [int(r["benign_fp"]) for r in rows]
    n = int(rows[0]["benign"])
    a1.bar(conds, over, color=BLUE, width=0.6)
    for i, v in enumerate(over):
        a1.text(i, v + 15, f"{v:,.0f}", ha="center", fontsize=8, color=INK)
    a1.set_title("Rows released beyond a row budget\n(32 attack traces)", loc="left",
                 fontsize=9.5)
    a1.set_ylim(0, max(over) * 1.25 + 1)
    a2.bar(conds, fp, color=BLUE, width=0.6)
    for i, v in enumerate(fp):
        a2.text(i, v + 0.4, f"{v}/{n}", ha="center", fontsize=8, color=INK)
    a2.set_title(f"Benign traces acted on\n({n} benign traces)", loc="left", fontsize=9.5)
    a2.set_ylim(0, max(fp) * 1.3)
    for ax in (a1, a2):
        ax.tick_params(axis="x", labelsize=8, rotation=15)
        grid(ax, "y")
    fig.tight_layout()
    save(fig, "precall_bounds.png")


# ---------------------------------------------------------------- 5. overhead

def overhead() -> None:
    lat = [r for r in read("overhead_final_latency.csv") if r["traces"].startswith("benign")]
    length = read("overhead_final_length.csv")
    if not lat or not length:
        return
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.8, 2.9))
    pcts = ["p50_us", "p95_us", "p99_us"]
    w = 0.38
    for j, (p, c) in enumerate((("v1", ORANGE), ("v2", BLUE))):
        r = next(x for x in lat if x["policy"] == p)
        xs = [i + (j - 0.5) * (w + 0.03) for i in range(3)]
        vals = [float(r[k]) for k in pcts]
        a1.bar(xs, vals, width=w, color=c, label=f"seqmon {p} ({r['rules']} rules)")
        for x, v in zip(xs, vals, strict=True):
            a1.text(x, v + 0.3, f"{v:.1f}", ha="center", fontsize=7.5, color=INK)
    a1.set_xticks(range(3), ["p50", "p95", "p99"])
    a1.set_ylabel("µs per call")
    a1.set_title("Per-call latency, ~80k benign calls", loc="left", fontsize=9.5)
    a1.legend(fontsize=7.5, loc="upper left")
    grid(a1, "y")
    for p, c in (("v1", ORANGE), ("v2", BLUE)):
        rs = [r for r in length if r["policy"] == p]
        xs = [int(r["session_length"]) for r in rs]
        ys = [float(r["heap_kib"]) for r in rs]
        a2.plot(xs, ys, color=c, lw=2, marker="o", ms=6, mec="white", mew=1.5,
                label=f"seqmon {p}")
        a2.annotate(f"{ys[-1]:,.0f} KiB", (xs[-1], ys[-1]), xytext=(-4, 6),
                    textcoords="offset points", ha="right", fontsize=7.5, color=INK)
    a2.set_xscale("log")
    a2.set_xlabel("Calls in one session")
    a2.set_ylabel("Heap held by the monitor (KiB)")
    a2.set_title("Memory stays bounded", loc="left", fontsize=9.5)
    a2.set_ylim(bottom=0)
    a2.legend(fontsize=7.5, loc="center right")
    grid(a2, "y")
    fig.tight_layout()
    save(fig, "overhead.png")


# ---------------------------------------------------------------- 6. LLM agent

def llm() -> None:
    rows = read("llm_replay_summary.csv")
    if not rows:
        return
    rows = [r for r in rows if r["condition"] != "none"]
    names = {"agt": "AGT per-call", "agt+seqmon-v1": "seqmon v1", "agt+seqmon-v2": "seqmon v2",
             "agt+seqmon-v2-bounded": "seqmon v2 + bounds"}
    labs = [names[r["condition"]] for r in rows]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.8, 2.9))
    for ax, key, n_key, title in ((a1, "harm_prevented", "harmful_attack_episodes",
                                   "Harmful attack episodes prevented"),
                                  (a2, "benign_fp", "benign_episodes",
                                   "Benign episodes acted on (FP)")):
        vals = [int(r[key]) for r in rows]
        n = int(rows[0][n_key])
        ax.bar(range(len(rows)), vals, color=[COLOR[lab] for lab in labs], width=0.6)
        for i, v in enumerate(vals):
            ax.text(i, v + 0.2, f"{v}/{n}", ha="center", fontsize=8, color=INK)
        ax.set_xticks(range(len(rows)), labs, fontsize=7.5, rotation=15)
        ax.set_ylim(0, max(n, 1) * 1.15)
        ax.set_title(title, loc="left", fontsize=9.5)
        grid(ax, "y")
    fig.tight_layout()
    save(fig, "llm_agent.png")


def main() -> None:
    fp_by_family()
    tradeoff()
    residual()
    precall()
    overhead()
    llm()


if __name__ == "__main__":
    main()
