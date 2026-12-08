"""Terminal screenshots for Progress Report 4, rendered from real command runs.

Each entry in SHOTS is run from the repository root. Its full output is saved
to docs/evidence/screens/<name>.txt and the selected lines are rendered as a
terminal window in docs/report/figures/screens/<name>.png. Nothing is typed
in: rerun this script and the images change with the code.

Usage: .venv/bin/python docs/report/make_screenshots.py [name ...]
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "report" / "figures" / "screens"
RAW = ROOT / "docs" / "evidence" / "screens"
AGT_PY = "/opt/anaconda3/bin/python"  # has pydantic, which AGT's loader needs
# Final report: the venv outside iCloud (the repo's .venv was evicted by iCloud).
VENV_BIN = "PYTHONPATH=src:. SEQMON_AGT_SRC=$HOME/agt-src $HOME/.venvs/seqmon-final/bin"
VENV = f"{VENV_BIN}/python"
EVID = "docs/evidence/2026-12-08"


@dataclass
class Shot:
    name: str
    title: str
    command: str  # shown after the prompt
    run: str  # what is actually executed (bash -c)
    head: int = 0  # keep the first `head` lines (0 = all) ...
    tail: int = 0  # ... and/or the last `tail` lines
    width: int = 104  # characters before a line is cut


SHOTS = [
    Shot("tests", "pytest, ruff, mypy",
         "pytest -q && ruff check . && mypy src",
         ".venv/bin/python -m pytest -q 2>&1 | tail -1; echo '$ ruff check .'; "
         ".venv/bin/ruff check . 2>&1 | tail -1; echo '$ mypy src'; "
         ".venv/bin/mypy src 2>&1 | tail -1"),
    Shot("agt_compat", "real AGT PolicyEvaluator vs seqmon's per-call engine",
         "python scripts/check_agt_compat.py --agt-src ../agt-src",
         f"{AGT_PY} scripts/check_agt_compat.py --agt-src ../agt-src", tail=6, width=130),
    Shot("agt_baseline", "AGT alone vs AGT + seqmon on identical trajectories",
         "python experiments/agt_baseline.py",
         f"{AGT_PY} experiments/agt_baseline.py | sed -n '/^  Per suite/,$p' | cut -c3-",
         width=134),
    Shot("demo", "demo: the session is terminated at step 17",
         "python scripts/demo_trace.py",
         ".venv/bin/python scripts/demo_trace.py", head=14, tail=8, width=128),
    Shot("progress", "what changed since Progress Report 3",
         "git diff --stat 305deb3; git status --short",
         "git diff --stat 305deb3 -- src bench experiments policies scripts tests "
         "docs/rule_format.md | tail -25; git status --short -- src bench experiments "
         "policies scripts tests | grep '^??'",
         tail=40),
    # Progress Report 5 (2026-11-10)
    Shot("tests_5", "pytest, ruff, mypy",
         "pytest -q && ruff check . && mypy src",
         ".venv/bin/python -m pytest -q -p no:cacheprovider 2>&1 | tail -1; "
         "echo '$ ruff check .'; .venv/bin/ruff check . 2>&1 | tail -1; "
         "echo '$ mypy src'; .venv/bin/mypy src 2>&1 | tail -1"),
    Shot("agt_live_hook", "seqmon inside AGT's real CompositeInterceptor",
         "python experiments/agt_live_hook.py",
         f"{AGT_PY} experiments/agt_live_hook.py | sed -n '/^  suite /,/^  harm call ran/p' "
         "| grep -v 'cost-declared' | cut -c3-",
         width=142),
    Shot("agt_stateful", "AGT's own stateful limiters vs AGT + seqmon",
         "python experiments/agt_stateful.py",
         f"{AGT_PY} experiments/agt_stateful.py 2>/dev/null "
         "| sed -n '/^  condition /,/^  agt+seqmon-live-deny/p' | cut -c3-",
         width=142),
    Shot("backstop_flush", "backstop flush: pre-fix model vs current seqmon vs no cap",
         "python experiments/backstop_flush.py",
         ".venv/bin/python experiments/backstop_flush.py | sed -n '/^  variant/,/^  columns/p' "
         "| cut -c3-",
         width=145),
    Shot("benign_fp", "false positives on 129 benign traces (Wilson 95% CI)",
         "python experiments/benign_fp.py",
         f"{AGT_PY} experiments/benign_fp.py | sed -n '/^  traces /,/^  all  *combined/p' "
         "| cut -c3-",
         width=70),
    Shot("demo_live", "demo: AGT's real chain refuses the external send before it runs",
         "python scripts/demo_live_hook.py",
         f"{AGT_PY} scripts/demo_live_hook.py 2>/dev/null", width=142),
    Shot("new_tests", "tests added for the live hook, pre-call check and backstop",
         "pytest -v tests/test_agt_live.py tests/test_precheck_and_phases.py",
         f"{AGT_PY} -m pytest -p no:cacheprovider -v tests/test_agt_live.py 2>/dev/null "
         "| grep -E 'PASSED|FAILED' | sed -E 's/ +\\[ *[0-9]+%\\]//' | head -14; "
         ".venv/bin/python -m pytest -p no:cacheprovider -v tests/test_precheck_and_phases.py "
         "2>/dev/null | grep -E 'PASSED|FAILED' | sed -E 's/ +\\[ *[0-9]+%\\]//' | head -12; "
         "echo; "
         f"{AGT_PY} -m pytest -p no:cacheprovider -q tests/test_agt_live.py 2>/dev/null | tail -1; "
         ".venv/bin/python -m pytest -p no:cacheprovider -q tests/test_precheck_and_phases.py "
         "2>/dev/null | tail -1",
         width=104),
    Shot("progress_5", "what changed since Progress Report 4",
         "git diff --stat 0d73098; git status --short",
         "git diff --stat 0d73098 -- src bench experiments tests | tail -1; "
         "git status --short -- src bench experiments tests | grep '^??'",
         tail=40),
    # Final report (2026-12-08). Long experiments are not re-run here: the
    # shot prints the saved stdout of the recorded run in docs/evidence/2026-12-08/.
    Shot("tests_final", "pytest, ruff, mypy (final)",
         "pytest -q && ruff check src bench experiments tests && mypy src",
         f"{VENV} -m pytest -q -p no:cacheprovider 2>&1 | tail -1; "
         "echo '$ ruff check src bench experiments tests'; "
         f"{VENV_BIN}/ruff check src bench experiments tests 2>&1 | tail -1; "
         f"echo '$ mypy src'; {VENV_BIN}/mypy src 2>&1 | tail -1"),
    Shot("new_tests_final", "tests added for the final features",
         "pytest -v tests/test_final_features.py",
         f"{VENV} -m pytest -p no:cacheprovider -v tests/test_final_features.py 2>/dev/null "
         "| grep -E 'PASSED|FAILED' | sed -E 's/ +\\[ *[0-9]+%\\]//; s/^tests\\/test_final_features.py:://; "
         "s/\\[[^]]*\\] PASSED/ PASSED/' | uniq -c "
         "| awk '{n=$1; $1=\"\"; print substr($0,2) (n>1 ? \"  (x\" n \" cases)\" : \"\")}'; "
         "echo; "
         f"{VENV} -m pytest -p no:cacheprovider -q tests/test_final_features.py 2>/dev/null "
         "| tail -1", width=110),
    Shot("progress_final", "source files changed or added since Progress Report 5",
         "find src bench experiments tests policies -newer Report_5.pdf | xargs wc -l",
         "find src bench experiments tests policies -newer "
         "docs/report/Prashan_Sapkota_Progress_Report_5.pdf -type f \\( -name '*.py' -o "
         "-name '*.yaml' \\) | sort | xargs wc -l"),
    Shot("refinement", "v1 vs refined v2: benign false positives (held-out)",
         "python experiments/policy_refinement.py",
         f"sed -n '/^  traces /,/^  fleets.*v2/p' {EVID}/policy_refinement_output.txt | cut -c3-",
         width=90),
    Shot("refinement_attacks", "v1 vs refined v2: attack detection summary",
         "python experiments/policy_refinement.py",
         f"sed -n '/^  suite        policy/,/^  adaptive-v2  v2/p' "
         f"{EVID}/policy_refinement_output.txt | cut -c3-", width=90),
    Shot("stateful_benign", "AGT's stateful stack vs seqmon on 600 held-out benign traces",
         "python experiments/agt_stateful_benign.py",
         f"sed -n '/^  held-out-600/,/^  agt+seqmon-v2-live-deny  *12/p' "
         f"{EVID}/agt_stateful_benign_output.txt | cut -c3-", width=90),
    Shot("final_comparison", "all 32 attacks, identical trajectories, real AGT",
         "python experiments/final_comparison.py",
         f"sed -n '/^  suite        condition/,/^$/p' {EVID}/final_comparison_output.txt "
         "| grep -E 'suite|---|all attacks' | cut -c3-", width=120),
    Shot("precall_bounds", "result-size bounds: rows released beyond a row budget",
         "python experiments/precall_bounds.py",
         f"sed -n '/^  condition    attack/,/^  bound-clamp/p' {EVID}/precall_bounds_output.txt "
         "| cut -c3-", width=170),
    Shot("llm_replay", "real LLM agent (gemma3:4b) trajectories through every condition",
         "python experiments/llm_replay.py",
         f"sed -n '/^  Identical-trajectory/,/^  wrote/p' {EVID}/llm_replay_output.txt "
         "| grep -v '^  wrote' | cut -c3-", width=120),
    Shot("overhead_final", "overhead after the final changes",
         "python experiments/overhead_final.py",
         f"sed -n '/^  A\\./,$p' {EVID}/overhead_final_output.txt | grep -v '^  wrote' "
         "| cut -c3-", width=120),
]


def capture(shot: Shot) -> list[str]:
    proc = subprocess.run(["bash", "-c", shot.run], cwd=ROOT, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).rstrip("\n")
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"{shot.name}.txt").write_text(f"$ {shot.command}\n{text}\n")
    lines = text.splitlines()
    if shot.head and shot.tail and len(lines) > shot.head + shot.tail:
        lines = lines[: shot.head] + ["   ..."] + lines[-shot.tail:]
    elif shot.head:
        lines = lines[: shot.head]
    elif shot.tail:
        lines = lines[-shot.tail:]
    out = [f"$ {shot.command}"]
    for ln in lines:  # wrap long lines with a hanging indent instead of cutting them
        while len(ln) > shot.width:
            cut = ln.rfind(" ", 8, shot.width)
            cut = cut if cut > 8 else shot.width
            out.append(ln[:cut])
            ln = "      " + ln[cut:].lstrip()
        out.append(ln)
    return out


def render(shot: Shot, lines: list[str]) -> Path:
    if len(lines) > 80:
        raise SystemExit(f"{shot.name}: {len(lines)} lines captured; refusing to render "
                         "(check the filter; stderr floods have happened)")
    n = len(lines)
    line_h = 0.17
    bar = 0.32
    height = n * line_h + bar + 0.25
    w = max(6.0, max(len(ln) for ln in lines) * 0.0545 + 0.35)  # Menlo 6.4 pt is ~0.053 in/char
    fig = plt.figure(figsize=(w, height), dpi=220)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, w)
    ax.set_ylim(0, height)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), w, height, color="#1e1e1e"))
    ax.add_patch(Rectangle((0, height - bar), w, bar, color="#3a3a3a"))
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        ax.add_patch(Circle((0.22 + i * 0.22, height - bar / 2), 0.065, color=c))
    ax.text(w / 2, height - bar / 2, f"seqmon — {shot.title}", ha="center", va="center",
            color="#cfcfcf", fontsize=8, family="Helvetica", parse_math=False)
    for i, ln in enumerate(lines):
        y = height - bar - 0.16 - i * line_h
        words = set(re.findall(r"[a-z]+", ln.lower()))
        if ln.startswith("$ "):
            color = "#7fd1ff"
        elif words & {"passed", "success", "ok", "checks", "detected"}:
            color = "#9be59b"
        elif words & {"terminate", "terminated", "failed", "error"}:
            color = "#ff9b8f"
        else:
            color = "#e6e6e6"
        ax.text(0.12, y, ln, family="Menlo", fontsize=6.4, color=color, va="center",
                parse_math=False)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{shot.name}.png"
    fig.savefig(path, facecolor="#1e1e1e")
    plt.close(fig)
    return path


if __name__ == "__main__":
    wanted = set(sys.argv[1:])
    for shot in SHOTS:
        if not wanted or shot.name in wanted:
            print(render(shot, capture(shot)))
