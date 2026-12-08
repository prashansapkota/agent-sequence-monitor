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


_AGENT_OS_SRC = "agent-governance-python/agent-os/src"


def load_agt_runtime(agt_src: str | Path | None = None) -> types.SimpleNamespace:
    """Import AGT's runtime classes (``agent_os``) from a local checkout.

    Unlike :func:`load_agt`, this imports the real ``agent_os`` package,
    which the live interceptor chain and AGT's stateful limiters live in.
    The checkout's ``agent-governance-python/agent-os/src`` is put first on
    ``sys.path``; if an ``agent_os`` from elsewhere is already imported (or
    wins the import), :class:`AGTUnavailable` is raised rather than silently
    running a different AGT.

    Returns:
        A namespace with ``base`` (``agent_os.integrations.base``:
        ``ToolCallRequest``, ``ToolCallResult``, ``CompositeInterceptor``,
        ``PolicyInterceptor``, ``GovernancePolicy``, ``ExecutionContext``,
        ``BaseIntegration``), ``sliding`` (``agent_os.mcp_sliding_rate_limiter``),
        ``budget`` (``agent_os.policies.budget``), ``rate_limiting``
        (``agent_os.policies.rate_limiting``) and ``root`` (the checkout).

    Raises:
        AGTUnavailable: If the checkout or AGT's dependencies are missing.
    """
    root = (Path(agt_src) if agt_src is not None else default_agt_src()).resolve()
    src = root / _AGENT_OS_SRC
    if not (src / "agent_os").is_dir():
        raise AGTUnavailable(f"agent_os not found under {root}")
    loaded = sys.modules.get("agent_os")
    if loaded is not None:
        where = Path(getattr(loaded, "__file__", "") or "").resolve()
        if src not in where.parents:
            raise AGTUnavailable(f"a different agent_os is already imported ({where})")
    elif str(src) not in sys.path:
        sys.path.insert(0, str(src))
    try:
        base = importlib.import_module("agent_os.integrations.base")
        sliding = importlib.import_module("agent_os.mcp_sliding_rate_limiter")
        budget = importlib.import_module("agent_os.policies.budget")
        rate_limiting = importlib.import_module("agent_os.policies.rate_limiting")
    except ImportError as exc:
        raise AGTUnavailable(f"cannot import agent_os from {src}: {exc}") from exc
    where = Path(sys.modules["agent_os"].__file__ or "").resolve()
    if src not in where.parents:
        raise AGTUnavailable(f"agent_os resolved to {where}, not the checkout {src}")
    return types.SimpleNamespace(
        base=base, sliding=sliding, budget=budget, rate_limiting=rate_limiting, root=root
    )


PROVENANCE_FILES = (
    "integrations/base.py",
    "mcp_sliding_rate_limiter.py",
    "policies/budget.py",
    "policies/rate_limiting.py",
    "policies/evaluator.py",
    "policies/schema.py",
)


def agt_provenance(agt_src: str | Path | None = None) -> dict[str, str]:
    """Which AGT a result ran against: commit, describe, version, file hashes.

    Read-only: runs ``git rev-parse`` / ``git describe`` in the checkout and
    hashes the AGT source files the experiments execute.
    """
    import hashlib
    import subprocess

    root = (Path(agt_src) if agt_src is not None else default_agt_src()).resolve()

    def git(*args: str) -> str:
        try:
            out = subprocess.run(
                ["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60
            )
        except (OSError, subprocess.SubprocessError):
            return "?"
        return out.stdout.strip() or "?"

    info = {"path": str(root), "commit": git("rev-parse", "HEAD"),
            "describe": git("describe", "--tags", "--always")}
    pyproject = root / "agent-governance-python/agent-os/pyproject.toml"
    if pyproject.is_file():
        for line in pyproject.read_text(encoding="utf-8").splitlines():
            if line.startswith("version"):
                info["agent_os_version"] = line.split("=", 1)[1].strip().strip('"')
                break
    pol = root / "agent-governance-python/agent-os/src/agent_os"
    for rel in PROVENANCE_FILES:
        f = pol / rel
        info[f"sha256:{rel}"] = (
            hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f.is_file() else "missing"
        )
    return info
