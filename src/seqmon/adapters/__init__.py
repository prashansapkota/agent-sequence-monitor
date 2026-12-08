"""Adapters between a per-call governance engine and the sequence monitor.

``base`` defines the interfaces; ``fake_agt`` is an in-process stand-in for
the Microsoft Agent Governance Toolkit (AGT) per-call engine, used by the
demo and the tests. ``agt_real`` wraps AGT's real ``PolicyEvaluator``,
loaded lazily from a local checkout (optional; needs pydantic).
``agt_live`` is the live hook: :class:`SeqmonInterceptor` is an AGT
``ToolCallInterceptor`` placed last in AGT's real ``CompositeInterceptor``,
with a read-only pre-call check (see ``docs/agt_integration.md``).
"""

from .agt_live import (
    SeqmonInterceptor,
    ToolCallBlocked,
    ToolMapping,
    require_last,
    run_tool,
)
from .agt_real import (
    AGTPerCallEngine,
    AGTUnavailable,
    agt_provenance,
    load_agt,
    load_agt_runtime,
)
from .base import CallFeed, InterceptOutcome, PerCallEngine, PerCallVerdict
from .fake_agt import EscalationRecord, FakeAGTInterceptor, FakePerCallEngine

__all__ = [
    "AGTPerCallEngine",
    "AGTUnavailable",
    "CallFeed",
    "EscalationRecord",
    "FakeAGTInterceptor",
    "FakePerCallEngine",
    "InterceptOutcome",
    "PerCallEngine",
    "PerCallVerdict",
    "SeqmonInterceptor",
    "ToolCallBlocked",
    "ToolMapping",
    "agt_provenance",
    "load_agt",
    "load_agt_runtime",
    "require_last",
    "run_tool",
]
