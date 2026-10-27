"""Regenerate every result and figure in one command.

Runs the two worked-example scripts, the suite runner and the four
experiments in order, each in its own interpreter, and stops at the first
failure. Then runs the optional real-AGT baseline (experiments/agt_baseline.py)
with ``$SEQMON_AGT_PYTHON`` (an interpreter with pydantic) if set, else this
interpreter; it prints SKIPPED and carries on when AGT is unavailable.
Everything lands in results/ (gitignored).

Run:  python experiments/run_all.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STEPS = (
    "bench/adversarial/slow_exfiltration.py",
    "bench/benign/legitimate_reporting.py",
    "experiments/run_suite.py",
    "experiments/detection.py",
    "experiments/latency_damage.py",
    "experiments/threshold_sweep.py",
    "experiments/overhead.py",
)
# Optional: needs an AGT checkout and pydantic; skips itself otherwise.
OPTIONAL_STEPS = ("experiments/agt_baseline.py",)


def main() -> int:
    for step in STEPS:
        print(f"\n=== {step} " + "=" * max(0, 60 - len(step)), flush=True)
        t0 = time.perf_counter()
        code = subprocess.call([sys.executable, str(ROOT / step)], cwd=ROOT)
        if code != 0:
            print(f"\n{step} failed with exit code {code}", file=sys.stderr)
            return code
        print(f"--- {step} ok ({time.perf_counter() - t0:.1f}s)", flush=True)
    python = os.environ.get("SEQMON_AGT_PYTHON", sys.executable)
    for step in OPTIONAL_STEPS:
        print(f"\n=== {step} (optional, {python}) " + "=" * max(0, 40 - len(step)), flush=True)
        code = subprocess.call([python, str(ROOT / step)], cwd=ROOT)
        if code != 0:
            print(f"\n{step} failed with exit code {code}", file=sys.stderr)
            return code
    print(f"\nAll {len(STEPS)} steps passed (plus {len(OPTIONAL_STEPS)} optional). "
          f"Results in {ROOT / 'results'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
