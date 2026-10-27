"""A per-call engine backed by the REAL AGT ``PolicyEvaluator`` (optional).

Unlike :class:`~seqmon.adapters.FakePerCallEngine`, nothing here
re-implements AGT. :func:`load_agt` imports ``agent_os/policies/schema.py``
and ``evaluator.py`` straight from a local checkout of
https://github.com/microsoft/agent-governance-toolkit (tag v3.5.0 was used),
as a bare package, without importing the rest of ``agent_os``.

seqmon never hard-depends on AGT: this module imports nothing from AGT at
import time. AGT needs ``pydantic>=2.4,<3``; if it or the checkout is
missing, :func:`load_agt` raises :class:`AGTUnavailable` (an
``ImportError``), so callers can skip cleanly.

The context dict handed to AGT is :func:`~seqmon.adapters.fake_agt.event_context`,
the same one the fake uses. AGT defines no such convention (see
``docs/agt_integration.md`` and ``OPEN_QUESTIONS.md`` #4).
"""

from __future__ import annotations

import importlib
import os
import sys
import types
from pathlib import Path
from typing import Any

from ..events import ToolCallEvent
from .base import PerCallVerdict
from .fake_agt import event_context

_PKG = "agt_policies"
_POLICIES_SUBDIR = "agent-governance-python/agent-os/src/agent_os/policies"
_REPO_ROOT = Path(__file__).resolve().parents[3]


class AGTUnavailable(ImportError):
    """The AGT checkout or its dependency (pydantic) is not available."""


def default_agt_src() -> Path:
    """``$SEQMON_AGT_SRC`` if set, else ``../agt-src`` next to this repo."""
    env = os.environ.get("SEQMON_AGT_SRC")
    return Path(env) if env else _REPO_ROOT.parent / "agt-src"


def load_agt(agt_src: str | Path | None = None) -> types.ModuleType:
    """Import AGT's ``policies/schema.py`` + ``evaluator.py`` as a bare package.

    The package is registered as ``agt_policies`` in ``sys.modules``;
    calling this again returns the already loaded package.

    Raises:
        AGTUnavailable: If the checkout is not found or AGT's imports
            (pydantic) fail.
    """
    loaded = sys.modules.get(_PKG)
    if loaded is not None and hasattr(loaded, "evaluator"):
        return loaded
    root = Path(agt_src) if agt_src is not None else default_agt_src()
    pol_dir = root / _POLICIES_SUBDIR
    if not pol_dir.is_dir():
        raise AGTUnavailable(f"AGT policies package not found under {root}")
    pkg = types.ModuleType(_PKG)
    pkg.__path__ = [str(pol_dir)]
    sys.modules[_PKG] = pkg
    try:
        importlib.import_module(f"{_PKG}.schema")
        importlib.import_module(f"{_PKG}.evaluator")
    except ImportError as exc:
        for name in [m for m in sys.modules if m == _PKG or m.startswith(_PKG + ".")]:
            del sys.modules[name]
        raise AGTUnavailable(f"cannot import AGT policies from {pol_dir}: {exc}") from exc
    return pkg


class AGTPerCallEngine:
    """A :class:`~seqmon.adapters.PerCallEngine` that asks AGT itself.

    Args:
        evaluator: An AGT ``PolicyEvaluator`` (``agt_policies.evaluator``).
    """

    def __init__(self, evaluator: Any) -> None:
        self.evaluator = evaluator

    @classmethod
    def from_policy_file(
        cls, path: str | Path, agt_src: str | Path | None = None
    ) -> AGTPerCallEngine:
        """Load ``path`` with AGT's own ``PolicyDocument.from_yaml``.

        AGT's pydantic loader reads ``rules``/``defaults`` and ignores the
        ``sequence_*`` keys, so one combined file drives both layers.
        """
        pkg = load_agt(agt_src)
        doc = pkg.schema.PolicyDocument.from_yaml(Path(path))
        return cls(pkg.evaluator.PolicyEvaluator(policies=[doc]))

    def check(self, event: ToolCallEvent) -> PerCallVerdict:
        """Evaluate one call with AGT's ``PolicyEvaluator.evaluate``.

        AGT already fails closed on evaluation errors, so no catch here.
        """
        decision = self.evaluator.evaluate(event_context(event))
        action = decision.action
        return PerCallVerdict(
            allowed=bool(decision.allowed),
            action=str(getattr(action, "value", action)),
            matched_rule=decision.matched_rule,
            reason=str(decision.reason),
        )
