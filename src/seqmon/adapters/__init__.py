"""Adapters between a per-call governance engine and the sequence monitor.

``base`` defines the interfaces; ``fake_agt`` is an in-process stand-in for
the Microsoft Agent Governance Toolkit (AGT) per-call engine, used by the
demo and the tests. ``agt_real`` wraps AGT's real ``PolicyEvaluator``,
loaded lazily from a local checkout (optional; needs pydantic). There is no
hook into AGT's live interceptor chain yet; the verified integration point
and the open questions are in ``docs/agt_integration.md`` and
``OPEN_QUESTIONS.md``.
"""

from .agt_real import AGTPerCallEngine, AGTUnavailable, load_agt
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
    "load_agt",
]
