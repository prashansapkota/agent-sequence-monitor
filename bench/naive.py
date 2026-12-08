"""Naive baseline evaluator: rescan the whole session history on every event.

This is what a sequence check looks like without incremental state -- the
obvious implementation, and the one ``ExecutionContext.history`` invites.
It exists for two reasons:

1. **Overhead baseline.** Per-event cost grows linearly with session
   length, which is the contrast the overhead experiment draws against
   ``SequenceEvaluator``'s O(rules) per event.
2. **Oracle.** It computes each rule directly from its definition, with no
   deques, running sums or eviction, so agreement with the incremental
   evaluator on random traces is evidence the incremental bookkeeping is
   right (see ``tests/test_bench.py``).

One intentional difference: there is no ``max_events`` backstop. Since
2026-11-10 the incremental evaluator's backstop no longer loses sum or
distinct information (see ``seqmon.state``), so the ``backstop-flush``
evasion no longer diverges; a count-like window still keeps only the newest
``cap`` events, which cannot change a verdict because limits stay below the
cap. Sums are exact decimal sums of each value's repr, as in the evaluator.

It applies the same input contract as the incremental evaluator (see
``seqmon.evaluator``), written out directly: a late timestamp is raised to
the session's latest one, and a session idle for at least the longest
rule window forgets which rules have already fired.
"""

from __future__ import annotations

import math
from dataclasses import replace
from fractions import Fraction

from seqmon import (
    Aggregate,
    CumulativeConstraint,
    OrderingConstraint,
    RateConstraint,
    ScopeConstraint,
    SequencePolicy,
    ToolCallEvent,
)


class NaiveEvaluator:
    """Evaluates a policy by rescanning full history on every event.

    Fires each rule at most once per session, like the incremental
    evaluator's default.
    """

    def __init__(self, policy: SequencePolicy) -> None:
        self.policy = policy
        self.history: list[ToolCallEvent] = []
        self._fired: set[tuple[str, str]] = set()
        self._last: dict[str, float] = {}
        # Per session: timestamp at which it last started fresh (idle reset).
        # Only the require-mode ordering check looks back past its window,
        # so only it needs this.
        self._epoch: dict[str, float] = {}
        self._idle_ttl = max((r.window for r in policy.rules), default=0.0)

    def observe(self, event: ToolCallEvent) -> list[tuple[str, float]]:
        """Return ``(rule name, observed value)`` for each new violation."""
        sid = event.session_id
        last = self._last.get(sid)
        if last is not None:
            if event.timestamp < last:
                event = replace(event, timestamp=last)
            elif self._idle_ttl > 0 and event.timestamp - last >= self._idle_ttl:
                self._fired = {k for k in self._fired if k[0] != sid}
                self._epoch[sid] = event.timestamp
        self._last[sid] = event.timestamp
        self.history.append(event)
        now = event.timestamp
        out: list[tuple[str, float]] = []

        for rule in self.policy.rules:
            ordering = isinstance(rule, OrderingConstraint)
            if not ordering and not rule.matches_action(event.action):
                continue
            cutoff = now - rule.window
            # The deliberate O(history) step: every event, every rule.
            live = [
                e for e in self.history
                if e.session_id == event.session_id and e.timestamp > cutoff
            ]

            if isinstance(rule, CumulativeConstraint):
                hits = [e for e in live if rule.matches_action(e.action)]
                if rule.aggregate is Aggregate.SUM:
                    # Exact decimal sum of what each value was written as
                    # (Fraction of the repr), compared exactly (BUG-001/002).
                    exact = sum(
                        (Fraction(repr(e.value(rule.attribute))) for e in hits), Fraction(0)
                    )
                    observed = float(exact)
                    breached = exact > Fraction(repr(rule.threshold))
                else:
                    if rule.aggregate is Aggregate.COUNT:
                        observed = float(len(hits))
                    else:
                        observed = float(
                            len({e.resource for e in hits if e.resource is not None})
                        )
                    breached = observed > rule.threshold
            elif isinstance(rule, RateConstraint):
                observed = float(sum(1 for e in live if rule.matches_action(e.action)))
                breached = observed > rule.max_calls
            elif isinstance(rule, OrderingConstraint) and rule.mode == "require":
                if event.action != rule.after or event.action == rule.before:
                    continue
                if any(e.action == rule.before for e in live[:-1]):
                    continue
                epoch = self._epoch.get(sid, -math.inf)
                earlier = [
                    e.timestamp for e in self.history[:-1]
                    if e.session_id == sid and e.action == rule.before and e.timestamp >= epoch
                ]
                observed, breached = (now - max(earlier) if earlier else math.inf), True
            elif ordering:
                if event.action != rule.after or event.action == rule.before:
                    continue
                prior = [e for e in live[:-1] if e.action == rule.before]
                if not prior:
                    continue
                observed, breached = now - prior[-1].timestamp, True
            elif isinstance(rule, ScopeConstraint):
                if event.resource is None or event.resource in rule.allowed:
                    continue
                observed = float(sum(
                    1 for e in live
                    if rule.matches_action(e.action)
                    and e.resource is not None
                    and e.resource not in rule.allowed
                ))
                breached = observed > rule.max_outside
            else:  # pragma: no cover
                continue

            key = (event.session_id, rule.name)
            if breached and key not in self._fired:
                self._fired.add(key)
                out.append((rule.name, observed))
        return out
