"""Live hook: seqmon as the LAST interceptor in AGT's real interceptor chain.

AGT's per-call interface is ``ToolCallInterceptor.intercept(request) ->
ToolCallResult`` (``agent_os/integrations/base.py``), and
``CompositeInterceptor`` calls each member in order and returns the first
refusal. :class:`SeqmonInterceptor` implements that protocol, so it is added
to a real ``CompositeInterceptor`` like any AGT interceptor. Placed last, it
sees only calls every earlier interceptor allowed. Nothing from AGT is
imported at module import time; the ``ToolCallResult`` class is taken from
the AGT checkout on first use (or passed in).

Per call there are two steps, because some quantities exist only after the
tool runs:

``intercept(request)`` -- before the tool runs
    1. Resolve the session (see below); refuse if seqmon already ended it.
    2. Build a ``ToolCallEvent`` stamped by this adapter's ``clock`` (never
       a timestamp from the agent or the request), with the resource and any
       quantities *declared* in the arguments (:class:`ToolMapping`).
    3. ``precheck``: would the call violate a rule if it ran? This is
       read-only. A TERMINATE violation refuses the call and ends the
       session; an ESCALATE violation asks the ``approver`` and refuses (and
       ends the session) if it says no. So for ordering, rate, count,
       distinct and scope rules -- and ``sum`` rules over a declared
       quantity -- the tripping call itself does not run.
    4. Otherwise commit the call's non-``sum`` part (``on_call_start``)
       under the same lock, so a concurrent call already sees it, and allow.

``complete(request, ...)`` -- after the tool returns
    Commit the real quantities (rows returned, actual cost) to the ``sum``
    rules (``on_call_end``). A breach found here is acted on at the
    session level.

Result-size rules before the call (2026-12-08). Rows returned are only
known after a query runs, but most data tools take an upper bound on them
(a ``LIMIT``, a page size). With ``ToolMapping.bound_arg`` and
``bounds="block"`` the pre-call check assumes the worst case -- the call
returns its full bound -- so a call that *could* cross a result-size
threshold is refused before it runs. ``bounds="clamp"`` instead rewrites
the bound to the remaining headroom (AGT's ``modified_arguments``) and
refuses only when no headroom is left. ``default_bound`` makes the
integration impose a page size on calls that declare none. Either way the
threshold is never crossed by a well-behaved tool; a tool returning more
than its bound is still counted after the call. ``withhold_results=True``
covers tools with no bound: when the finished call ends the session,
:func:`run_tool` withholds its output from the agent (the tool ran, but
the data never reaches the model's context or an egress call).

Each rule sees each call exactly once (property-tested), so nothing is
counted twice; a refused call commits nothing.

Where the session id comes from (OPEN_QUESTIONS #4). AGT's
``ToolCallRequest`` has no session field, and the two AGT adapters that
build one (``crewai_adapter.py``, ``pydantic_ai_adapter.py``, v3.5.0) set
only ``tool_name``, ``arguments`` and ``agent_id``. The session id lives on
``ExecutionContext.session_id``, which ``PolicyInterceptor`` receives at
construction. So, in order: a bound ``context`` (the
``PolicyInterceptor`` pattern; trusted, created by the integration), a
``session_resolver`` callback, ``request.metadata["session_id"]`` (set by
the embedding integration, never by the model), then ``request.agent_id``
(counted in ``session_fallbacks``: state is then per agent). With none of
these the call is refused (fail closed, like AGT's evaluator).

Where result quantities come from (OPEN_QUESTIONS #5).
``BaseIntegration.post_execute(ctx, output_data)`` is *not* used: in v3.5.0
it receives no tool name or call id, and most adapters call it once per
model response or agent run (anthropic, openai, gemini, mistral), not once
per tool call. ``complete`` is therefore called by whatever runs the tool
(:func:`run_tool` does it).
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..evaluator import Violation
from ..events import ToolCallEvent
from ..monitor import SequenceMonitor
from ..response import Decision
from ..spec import Response
from .fake_agt import EscalationRecord

Approver = Callable[[str, Sequence[Violation]], bool]
"""Decides an escalation: ``(session_id, violations) -> approved``."""

_TOKEN = "seqmon_call"


def _deny_all(session_id: str, violations: Sequence[Violation]) -> bool:
    return False


def _number(value: Any) -> float | None:
    """A usable declared quantity, or None (bools, strings, NaN, inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


@dataclass(frozen=True)
class ToolMapping:
    """How one tool's arguments map onto a ``ToolCallEvent``.

    Attributes:
        resource_arg: Argument naming the resource touched (a table, a
            folder). ``None``: the call has no resource.
        magnitude_arg: Argument holding a quantity known before the call
            (e.g. a charge ``amount``); it becomes ``magnitude`` and is
            *declared*, so ``sum`` rules over ``magnitude`` are checked
            before the call. ``None``: magnitude is only known afterwards.
        attribute_args: Attribute name -> argument holding it, likewise
            declared (e.g. ``{"cost_usd": "amount"}``).
        bound_arg: Argument holding an upper bound on the post-call
            magnitude, e.g. a query ``limit`` (used when the interceptor's
            ``bounds`` is ``"block"`` or ``"clamp"``).
        default_bound: Bound imposed when ``bound_arg`` is missing; the
            argument is then added to the call (``modified_arguments``).

    A declared value comes from the agent's own arguments, so it is a claim:
    it decides the pre-call check only. The real value passed to
    :meth:`SeqmonInterceptor.complete` is what is committed, so understating
    it loses the pre-call block but not the post-call count.
    """

    resource_arg: str | None = "resource"
    magnitude_arg: str | None = None
    attribute_args: Mapping[str, str] = field(default_factory=dict)
    bound_arg: str | None = None
    default_bound: float | None = None


@dataclass
class _Pending:
    event: ToolCallEvent
    approved: tuple[Violation, ...] = ()


class SeqmonInterceptor:
    """An AGT ``ToolCallInterceptor`` backed by a :class:`SequenceMonitor`.

    Args:
        monitor: The sequence monitor (its policy decides everything).
        context: An AGT ``ExecutionContext`` to take ``session_id`` from
            (one interceptor per session, as with ``PolicyInterceptor``).
        session_resolver: ``request -> session id or None``.
        mappings: Per-tool :class:`ToolMapping`; ``default_mapping`` for
            the rest.
        clock: Time source used to stamp every event (seconds).
        approver: Decides ESCALATE violations. Default: deny (fail safe).
            Pass ``lambda s, v: True`` to model auto-approval.
        result_type: AGT's ``ToolCallResult`` class. Default: imported from
            the AGT checkout (``load_agt_runtime``) on first use.
        max_pending: Calls allowed between ``intercept`` and ``complete``;
            beyond that the oldest is forgotten (counted in
            ``abandoned_calls``).
        max_terminated: Terminated session ids remembered (oldest forgotten
            first, so memory is bounded; OPEN_QUESTIONS #12).
        principal_resolver: ``request -> principal or None``. Default:
            ``request.metadata["principal"]`` (set by the integration).
        bounds: ``"off"`` (default), ``"block"`` or ``"clamp"``; see the
            module docstring.
        withhold_results: Withhold the output of a call that ends the
            session (see :func:`run_tool`).

    Thread safety: one lock guards the monitor; it is held during the check
    and commit, never while the tool runs.
    """

    def __init__(
        self,
        monitor: SequenceMonitor,
        *,
        context: Any = None,
        session_resolver: Callable[[Any], str | None] | None = None,
        mappings: Mapping[str, ToolMapping] | None = None,
        default_mapping: ToolMapping | None = None,
        clock: Callable[[], float] = time.time,
        approver: Approver | None = None,
        result_type: Any = None,
        max_pending: int = 10_000,
        max_terminated: int = 100_000,
        principal_resolver: Callable[[Any], str | None] | None = None,
        bounds: str = "off",
        withhold_results: bool = False,
    ) -> None:
        if bounds not in ("off", "block", "clamp"):
            raise ValueError(f"bounds must be 'off', 'block' or 'clamp', got {bounds!r}")
        self.principal_resolver = principal_resolver
        self.bounds = bounds
        self.withhold_results = withhold_results
        self.clamped_calls = 0
        self.withheld_results = 0
        self.monitor = monitor
        self.context = context
        self.session_resolver = session_resolver
        self.mappings = dict(mappings or {})
        self.default_mapping = default_mapping or ToolMapping()
        self.clock = clock
        self.approver: Approver = approver or _deny_all
        self._result_type = result_type
        self.max_pending = max_pending
        self.max_terminated = max_terminated
        self._lock = threading.RLock()
        self._pending: OrderedDict[str, _Pending] = OrderedDict()
        self.terminated: OrderedDict[str, None] = OrderedDict()
        self.escalations: list[EscalationRecord] = []
        self.session_fallbacks = 0
        self.abandoned_calls = 0
        self.blocked_pre_call = 0
        self.errors = 0

    # ---------------------------------------------------------------- utils

    @property
    def result_type(self) -> Any:
        if self._result_type is None:
            from .agt_real import load_agt_runtime

            self._result_type = load_agt_runtime().base.ToolCallResult
        return self._result_type

    def _result(self, allowed: bool, reason: str | None = None,
                audit: dict[str, Any] | None = None,
                modified: dict[str, Any] | None = None) -> Any:
        if modified is not None:
            return self.result_type(allowed=allowed, reason=reason, audit_entry=audit,
                                    modified_arguments=modified)
        return self.result_type(allowed=allowed, reason=reason, audit_entry=audit)

    def principal_of(self, request: Any) -> str | None:
        """The principal the call acts for: resolver, then metadata."""
        if self.principal_resolver is not None:
            p = self.principal_resolver(request)
            if isinstance(p, str) and p:
                return p
        meta = getattr(request, "metadata", None) or {}
        p = meta.get("principal") if isinstance(meta, Mapping) else None
        return p if isinstance(p, str) and p else None

    def session_of(self, request: Any) -> str | None:
        """Resolve the session id; see the module docstring for the order."""
        ctx_sid = getattr(self.context, "session_id", None)
        if isinstance(ctx_sid, str) and ctx_sid:
            return ctx_sid
        if self.session_resolver is not None:
            sid = self.session_resolver(request)
            if isinstance(sid, str) and sid:
                return sid
        meta = getattr(request, "metadata", None) or {}
        sid = meta.get("session_id") if isinstance(meta, Mapping) else None
        if isinstance(sid, str) and sid:
            return sid
        agent = getattr(request, "agent_id", "")
        if isinstance(agent, str) and agent:
            self.session_fallbacks += 1
            return agent
        return None

    def _mapping(self, tool: str) -> ToolMapping:
        return self.mappings.get(tool, self.default_mapping)

    def _event(self, request: Any, sid: str) -> tuple[ToolCallEvent, list[str | None]]:
        tool = str(request.tool_name)
        args = request.arguments if isinstance(request.arguments, Mapping) else {}
        m = self._mapping(tool)
        resource = args.get(m.resource_arg) if m.resource_arg else None
        declared: list[str | None] = []
        magnitude = 0.0
        if m.magnitude_arg is not None:
            value = _number(args.get(m.magnitude_arg))
            if value is not None:
                magnitude = value
                declared.append(None)
        attributes: dict[str, float] = {}
        for name, arg in m.attribute_args.items():
            value = _number(args.get(arg))
            if value is not None:
                attributes[name] = value
                declared.append(name)
        agent = getattr(request, "agent_id", "") or sid
        event = ToolCallEvent(
            action=tool,
            agent_id=str(agent),
            session_id=sid,
            timestamp=float(self.clock()),
            resource=resource if isinstance(resource, str) and resource else None,
            magnitude=magnitude,
            attributes=attributes,
            metadata={"call_id": getattr(request, "call_id", "") or ""},
            principal=self.principal_of(request),
        )
        return event, declared

    def _bound(self, request: Any) -> tuple[float | None, dict[str, Any] | None]:
        """Declared upper bound on the call's magnitude, and the arguments to
        run with if the integration had to add one (``default_bound``)."""
        m = self._mapping(str(request.tool_name))
        if m.bound_arg is None:
            return None, None
        args = request.arguments if isinstance(request.arguments, Mapping) else {}
        value = _number(args.get(m.bound_arg))
        if value is not None and value >= 0:
            return value, None
        if m.default_bound is None:
            return None, None
        return float(m.default_bound), {**args, m.bound_arg: m.default_bound}

    def _terminate(self, sid: str) -> None:
        self.terminated[sid] = None
        self.terminated.move_to_end(sid)
        while len(self.terminated) > self.max_terminated:
            self.terminated.popitem(last=False)
        self.monitor.reset(sid)
        stale = [k for k, p in self._pending.items() if p.event.session_id == sid]
        for k in stale:
            del self._pending[k]

    def _ask(self, sid: str, pausing: list[Violation]) -> bool:
        approved = bool(self.approver(sid, pausing))
        self.escalations.append(EscalationRecord(
            sid, tuple(v.rule for v in pausing), approved, auto=False))
        return approved

    @staticmethod
    def _audit(phase: str, violations: Sequence[Violation]) -> dict[str, Any]:
        return {
            "source": "seqmon",
            "phase": phase,
            "rules": [v.rule for v in violations],
            "responses": [v.response.severity for v in violations],
            "observed": [v.observed for v in violations],
        }

    # ------------------------------------------------------------ protocol

    def intercept(self, request: Any) -> Any:
        """AGT ``ToolCallInterceptor.intercept``: allow or refuse one call."""
        with self._lock:
            try:
                return self._intercept(request)
            except Exception as exc:  # noqa: BLE001 -- fail closed, like AGT
                self.errors += 1
                return self._result(False, f"seqmon error (fail closed): {exc}")

    def _intercept(self, request: Any) -> Any:
        sid = self.session_of(request)
        if sid is None:
            return self._result(False, "seqmon: no session id (no context, metadata "
                                       "or agent_id); refused")
        if sid in self.terminated:
            return self._result(False, f"seqmon: session {sid} was terminated")
        event, declared = self._event(request, sid)
        modified: dict[str, Any] | None = None
        bound, modified = (None, None) if self.bounds == "off" else self._bound(request)
        if bound is not None and None not in declared:
            # Worst case: the call returns its whole bound.
            probe = replace(event, magnitude=bound)
            pre = self.monitor.precheck(probe, [*declared, None])
            sums = self.monitor.evaluator._sum_rules
            hit = [v for v in pre.violations
                   if v.rule in sums and v.response is not Response.WARN]
            if hit and self.bounds == "clamp":
                room = self.monitor.evaluator.headroom(event, [v.rule for v in hit])
                if room >= 1:
                    new = float(math.floor(min(room, bound)))
                    m = self._mapping(str(request.tool_name))
                    base = modified or dict(request.arguments)
                    assert m.bound_arg is not None
                    modified = {**base, m.bound_arg: int(new) if new.is_integer() else new}
                    pre = self.monitor.precheck(replace(event, magnitude=new),
                                                [*declared, None])
                    self.clamped_calls += 1
        else:
            pre = self.monitor.precheck(event, declared)
        breaking = [v for v in pre.violations if v.response is Response.BREAK]
        pausing = [v for v in pre.violations if v.response is Response.PAUSE]
        if breaking:
            self.monitor.responder.handle(breaking + pausing)
            self._terminate(sid)
            self.blocked_pre_call += 1
            return self._result(
                False, f"seqmon: {breaking[0].describe()}", self._audit("pre-call", breaking))
        if pausing:
            self.monitor.responder.handle(pausing)
            if not self._ask(sid, pausing):
                self._terminate(sid)
                self.blocked_pre_call += 1
                return self._result(
                    False, f"seqmon: escalation denied: {pausing[0].describe()}",
                    self._audit("pre-call", pausing))
        approved = {v.rule for v in pausing}
        started = self.monitor.evaluator.on_call_start(event)
        # Rules already handled (and approved) in the pre-call check are not
        # reported twice; WARN violations are reported here, once.
        decision = self.monitor._decide([v for v in started if v.rule not in approved])
        if approved:
            self.monitor.approve(sid, pausing)
        token = getattr(request, "call_id", "") or uuid.uuid4().hex
        meta = getattr(request, "metadata", None)
        if isinstance(meta, dict):
            meta[_TOKEN] = token
        self._pending[token] = _Pending(event, tuple(pausing))
        while len(self._pending) > self.max_pending:
            self._pending.popitem(last=False)
            self.abandoned_calls += 1
        audit = self._audit("pre-call", decision.violations) if decision.violations else None
        return self._result(True, None, audit, modified)

    def complete(
        self,
        request: Any,
        *,
        magnitude: float | None = None,
        attributes: Mapping[str, float] | None = None,
        success: bool = True,
    ) -> Decision:
        """Commit a finished call's real quantities; act on the session.

        Args:
            request: The request passed to :meth:`intercept`.
            magnitude: The real magnitude (e.g. rows returned). ``None``
                keeps the declared value (or 0).
            attributes: Real attribute values; they override declared ones.
            success: Whether the tool succeeded.

        Returns:
            The decision for the ``sum`` rules. If it terminates (or an
            escalation is denied) later calls in the session are refused.
        """
        with self._lock:
            meta = getattr(request, "metadata", None)
            token = (meta or {}).get(_TOKEN) if isinstance(meta, Mapping) else None
            token = token or getattr(request, "call_id", "")
            pending = self._pending.pop(token, None) if token else None
            if pending is None:
                return Decision()
            event = pending.event
            if event.session_id in self.terminated:
                return Decision()
            merged = dict(event.attributes)
            merged.update(attributes or {})
            event = replace(
                event,
                magnitude=event.magnitude if magnitude is None else float(magnitude),
                attributes=merged,
                success=success,
            )
            approved = {v.rule for v in pending.approved}
            ended = self.monitor.evaluator.on_call_end(event)
            decision = self.monitor._decide([v for v in ended if v.rule not in approved])
            sid = event.session_id
            if pending.approved:
                self.monitor.approve(sid, pending.approved)
            if decision.terminate:
                self._terminate(sid)
            elif decision.approval_required:
                pausing = [v for v in decision.violations if v.response is Response.PAUSE]
                if self._ask(sid, pausing):
                    self.monitor.approve(sid, pausing)
                else:
                    self._terminate(sid)
            if self.withhold_results and sid in self.terminated:
                decision.withhold = True
                self.withheld_results += 1
            return decision


class ToolCallBlocked(RuntimeError):
    """Raised by :func:`run_tool` when the interceptor chain refuses a call."""

    def __init__(self, reason: str | None) -> None:
        super().__init__(reason or "tool call refused")
        self.reason = reason


def run_tool(
    chain: Any,
    seqmon: SeqmonInterceptor,
    request: Any,
    tool: Callable[..., Any],
    quantities: Callable[[Any], tuple[float | None, Mapping[str, float] | None]] | None = None,
) -> Any:
    """Run one tool call through an AGT chain whose last member is ``seqmon``.

    ``chain.intercept(request)`` decides; if allowed, ``tool(**arguments)``
    runs, ``quantities(output)`` extracts ``(magnitude, attributes)`` and
    ``seqmon.complete`` commits them. A tool exception is committed with
    ``success=False`` and re-raised.

    Raises:
        ToolCallBlocked: If any interceptor in the chain refuses the call,
            or if the finished call ended the session and the interceptor
            withholds results (the tool ran; its output is not returned).
    """
    result = chain.intercept(request)
    if not result.allowed:
        raise ToolCallBlocked(result.reason)
    args = result.modified_arguments or request.arguments
    try:
        output = tool(**args)
    except Exception:
        seqmon.complete(request, success=False)
        raise
    magnitude, attrs = quantities(output) if quantities is not None else (None, None)
    decision = seqmon.complete(request, magnitude=magnitude, attributes=attrs)
    if decision.withhold:
        raise ToolCallBlocked("seqmon: result withheld; " + (
            decision.violations[0].describe() if decision.violations else "session ended"))
    return output


def require_last(chain: Any, seqmon: SeqmonInterceptor) -> None:
    """Raise ``ValueError`` unless ``seqmon`` is the last member of ``chain``.

    seqmon commits a call when it allows it, so an interceptor after it
    could refuse a call seqmon has already counted.
    """
    members = list(getattr(chain, "interceptors", []))
    if not members or members[-1] is not seqmon:
        raise ValueError("SeqmonInterceptor must be the last interceptor in the chain")
