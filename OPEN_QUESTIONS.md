# Open questions

Things this project could not verify from the AGT source, or decisions that
still need an answer. Each item says what was checked. Last updated 2026-12-08.

## AGT integration

1. **Pinned commit `5ed63c6e` does not exist upstream.** `git fetch origin
   5ed63c6e` in a fresh clone of microsoft/agent-governance-toolkit fails with
   `fatal: couldn't find remote ref 5ed63c6e`. Work since 2026-10-06 uses tag
   `v3.5.0` (`889c70ce`), the `agent_os_kernel` version the README names.
   Was `5ed63c6e` from a fork or a rewritten history? The README claims about
   `ExecutionContext.history` were re-checked at `v3.5.0` and hold.
2. **Which AGT version should the project target?** The YAML `PolicyDocument`
   format was removed from AGT `main` on 2026-07-29 (`4b8b2114`, "replace the
   v4 policy language with ACS v5"). It is still present at `v5.0.0`. Should
   the project stay on the v3.5/v4 YAML format, or move to ACS v5
   (`policy-engine/`)? ACS v5 has not been read.
3. **AGT's JSON schema rejects `sequence_rules`.** `policy_schema.json` has
   top-level `"additionalProperties": false`, so `jsonschema` reports
   `Additional properties are not allowed ('sequence_defaults',
   'sequence_rules' were unexpected)` (`scripts/check_agt_compat.py`). The
   pydantic loader accepts the same files and drops those keys. Options:
   upstream a schema change, keep sequence rules in a sibling file, or accept
   the `agentos validate` error. Undecided.
4. **Where do session id, timestamp, resource and magnitude come from?**
   `ToolCallRequest` has only `tool_name`, `arguments`, `call_id`,
   `agent_id`, `metadata`. A real adapter would need a convention (for
   example `metadata["session_id"]`). AGT defines none. The session id does
   exist on `integrations/base.py:ExecutionContext.session_id`. How it reaches
   an interceptor has not been traced.
   *Resolved 2026-11-10:* `SeqmonInterceptor` takes, in order, a bound
   `ExecutionContext` (the `PolicyInterceptor` pattern), a resolver,
   `metadata["session_id"]`, then `agent_id` (counted); none -> refuse. It
   stamps events with its own clock (answers #11 for the live path).
5. **Result-dependent quantities (rows returned) are only known after
   execution.** A pre-call `ToolCallInterceptor` cannot see them. Is
   `BaseIntegration.post_execute(ctx, output_data)` the right place, and does
   every framework integration call it? Not yet checked.
   *Resolved 2026-11-10:* no. In v3.5.0 `post_execute` gets no tool name or
   call id and most adapters call it once per model response. The tool
   runner calls `SeqmonInterceptor.complete` instead (`run_tool`).
   Consequence kept in the report: rows-read rules stay post-call.
   *Superseded 2026-12-08:* the live hook now enforces row budgets before the
   call by treating the query's `limit` (`ToolMapping.bound_arg`, with a
   `default_bound`) as its worst case: refuse (`bounds="block"`) or rewrite
   the limit to the remaining headroom (`bounds="clamp"`, AGT
   `modified_arguments`); results of a session-ending call can be withheld.
   `experiments/precall_bounds.py`: 4/32 -> 0/32 attacks release rows past a
   budget. Still open: tools whose result size has no bounding argument.
6. **Overlap with AGT's own stateful pieces.** `MCPSlidingRateLimiter`,
   `policies/rate_limiting.py`, `policies/budget.py` (v3.5.0) and Context
   Accumulation Governance (`main`) each cover part of the space. The report
   needs a fair comparison. Not done yet.
   *Done 2026-11-10* for the v3.5.0 pieces (`experiments/agt_stateful.py`).
   Context Accumulation Governance (`main` only) is still not compared.
   *Extended 2026-12-08* to the 120 family traces and 600 held-out traces
   (`experiments/agt_stateful_benign.py`) and to all 32 attacks with limits
   matched to the refined policy (`experiments/final_comparison.py`).
6a. **Real per-call baseline (2026-10-27).** `experiments/agt_baseline.py`
   now runs AGT's real `PolicyEvaluator` on every suite trace. It uses the
   context convention of `event_context` (`magnitude`, `resource`, ...),
   which AGT does not define, and AGT conditions have one field, so a row
   cap cannot be scoped to one tool. It also evaluates only the YAML
   `PolicyEvaluator`, not `PolicyInterceptor`, `MCPSlidingRateLimiter` or
   `BudgetTracker` (item 6).

## Design

7. **Ordering "B must be preceded by A"** (required predecessor). *Resolved
   2026-10-27:* implemented as `type: ordering, mode: require` with O(1)
   state (latest `before` timestamp per session). See
   `docs/rule_format.md`. Still open: no bench scenario or rule in
   `policies/example.yaml` uses it yet, so it has no detection numbers.
8. **The memory backstop is an evasion surface.** Padding a window with
   1,000+ zero-row calls pushes damaging events past the
   `max_events_per_window` cap (`backstop-flush` evasion scenario). The cap is
   now configurable, but configuring it does not fix this. Options: never shed
   events that carry magnitude, or alert when shedding starts. Undecided.
   *Resolved 2026-11-10:* both. Sum windows skip zero values and coalesce
   instead of dropping; distinct windows keep one slot per resource; a
   `BackstopAlert` is raised. `experiments/backstop_flush.py`.
9. **Cross-session correlation.** State is keyed by `session_id`, so splitting
   an attack across sessions evades every rule (`session-split`). Should there
   be an agent-level or tenant-level key?
   *Resolved 2026-12-08:* `key: session | agent | principal | global` with a
   bounded shared store; alerts still go to the session that crossed the
   line. `session-split` is now detected (`cross-session-exfiltration`).
   New open point: the principal comes from request metadata, so it is only
   as trustworthy as the orchestrator that sets it.
10. **ESCALATE semantics.** `FakeAGTInterceptor` asks an `approver` callback
    and by default approves (recorded as `auto=True`, and the demo says so).
    Since 2026-10-06 an approval re-arms the rule, so the next breach asks
    again. Should the call that trips ESCALATE itself be held instead?
    Holding it would need a pre-call integration (see 5).
11. **Timestamp trust.** Late timestamps are now clamped to the session's
    latest one. Far-future timestamps are bounded only if a `clock` is
    passed. Should the real adapter always stamp events itself (making the
    clock unnecessary), or take the framework's timestamps and pass a clock?
    Depends on question 4.
12. **Terminated-session ids.** `FakeAGTInterceptor.terminated` keeps one id
    per terminated session for ever, so it can keep refusing that session's
    calls. A real deployment would need a retention rule (or to push the
    termination into AGT's own session handling). Undecided.
13. **Benign false positives on the family suite (2026-11-10).** 51/120
    family traces trip a rule (42.5%). `read-then-exfiltrate` fires on every
    support-reply trace. Should that rule be scoped to external recipients
    only (needs a recipient attribute), and should bulk-read thresholds be
    per workload? Any change must be validated on a fresh seed set, not the
    120 traces it was tuned on.
    *Resolved 2026-12-08:* refined policy (`policies/refined.yaml`, role and
    destination filters, data classes, thresholds calibrated on family seeds
    0-4 + original 9). Held-out seeds 10-59: 42.7% -> 2.0% (12/600). The
    remainder is mostly `adhoc-analyst` exceeding the PII budget
    (`experiments/policy_refinement.py`).

## New after the final report (2026-12-08)

14. **Adaptive attackers.** 9 of 11 attacks written against the refined
    policy (`bench/suites/evasion_v2.py`) pass it. Fixed thresholds can only
    bound the damage per day (`results/residual_bounds.csv`). Would per-agent
    learned baselines help without raising false positives?
15. **Precision vs. detection.** Raising the in-scope hourly read limit to the
    calibrated 12,000 rows removed benign false positives and also the
    `backstop-flush` detection. Is a separate, lower-severity (`warn`) tier
    at the old limit worth the alert volume?
16. **LLM study size.** The LLM experiment uses one small local model
    (gemma3:4b) and a few runs per task. Results with stronger models and real
    tool back-ends are needed before any claim about rates.
