# Work log: seqmon (Detecting Cumulative Policy Violations in Autonomous AI Agents)

CSCI 412, Prashan Sapkota. Entries before 2026-10-06 are reconstructed from
`git log` / `git show` and checked against the code. They are not
contemporaneous notes.

---

## 2026-09-15: initial implementation (commits `42eefa7`, `96b5b9e`, `6261238`)

**Built** (`96b5b9e`, 17 files, +1,801 lines, first under
`agent-sequence-monitor/`; `6261238` moved everything to the repo root):

- `src/seqmon/events.py`: `ToolCallEvent` (action, agent_id, session_id,
  timestamp, resource, magnitude, success, metadata).
- `src/seqmon/spec.py`: YAML parser with all four constraint types:
  `cumulative` (sum / count / distinct), `rate`, `ordering` (forbidden pair
  `before` → `after` in a window) and `scope` (declared-resource allowlist
  with `max_outside` tolerance). Responses use AGT's `warn` / `pause` / `break`.
- `src/seqmon/state.py`: per-session, per-rule sliding windows (`_Window`:
  deque plus running sum and distinct-resource counter, evicted by event
  timestamp; `max_events` cap, default 10,000).
- `src/seqmon/evaluator.py`: `SequenceEvaluator.observe`, O(rules) per event.
  `Violation.events_elapsed` records detection latency.
- `src/seqmon/response.py`: `ResponseHandler` → `Decision`
  (terminate / approval_required).
- `src/seqmon/monitor.py`: `SequenceMonitor` facade (`from_file`, `observe`,
  `replay`).
- `policies/example.yaml`: six rules covering all four types.
- `bench/adversarial/slow_exfiltration.py` and
  `bench/benign/legitimate_reporting.py`: paired worked traces.
- `tests/test_seqmon.py`: 26 test functions.

**Note against the proposal plan.** Scope drift was planned for last. Its
evaluator exists from this first commit, built ahead of plan.

---

## 2026-09-28: evaluation harness, experiments, fixes (commit `ec4b486`)

**Built:** `bench/scenario.py` (labelled scenario format: `attack_start`,
`harm_index`, per-call `damage`); 30 seeded scenarios in `bench/suites/` (11
adversarial, 10 evasion, 9 benign); `bench/score.py`; `bench/naive.py`
(full-rescan baseline, doubles as a correctness oracle); `experiments/`
(`run_suite`, `detection`, `latency_damage`, `threshold_sweep`, `overhead`,
`run_all`). Tests grew from 30 to 110 (commit message; 98% coverage).

**Problems found and fixed:**

- **Scope rule ignored its window.** `_check_scope` kept a lifetime
  per-session counter in `SessionState.outside_scope`. Fix: it now records
  out-of-scope events in a sliding window (`state.record(...)`), and the
  counter was deleted. Effect: removed a false positive on a long benign
  session with occasional stray lookups. The `slow-scope-drift` evasion
  scenario (strays paced slower than the 1 h window) is now missed.
  Regression tests: `test_scope_tolerance_is_per_window_not_lifetime`,
  `test_scope_strays_inside_one_window_still_fire`.
- **Tests failed outside the repo root.** `POLICY = "policies/example.yaml"`
  was relative to the working directory. Fix:
  `Path(__file__).resolve().parents[1] / ...`.
- **Parser accepted bad values.** `max_calls: true` became 1 (bool is an int
  subclass). `allowed: [null]` became the resource `"None"`. `max_calls: lots`
  escaped as a bare `ValueError`. Probing a long multi-line YAML string with
  `Path.exists()` raised `OSError` ("File name too long"). Fix: `_number`,
  `_str_list` and single-line-only path probing in `load_policy`, all raising
  `SpecError`.
- **macOS hides the editable-install `.pth`.** In `.venv`,
  `_editable_impl_seqmon.pth` carries the `hidden` flag and Python skips it,
  so a bare `import seqmon` fails. Workaround: scripts insert `src/` into
  `sys.path`, and pytest uses `pythonpath = ["src", "."]`. (Re-confirmed
  2026-10-06: `ls -lO` shows `hidden,compressed,dataless`, and
  `cd / && .venv/bin/python -c "import seqmon"` gives
  `ModuleNotFoundError: No module named 'seqmon'`.)

**Findings reported, not fixed:**

- `distinct-table-sprawl` is always pre-empted by `resource-scope-drift` under
  `policies/example.yaml`. The leave-one-out ablation shows removing it loses
  no detection.
- Evasion: 8 of 10 evasion scenarios are missed (under-threshold-in-scope,
  window-hopping, backstop-flush, session-split, delayed-send, rate-pulsing,
  slow-scope-drift, budget-under-daily). `backstop-flush` exploits the
  10,000-event per-window cap. The naive oracle has no cap and catches a
  scaled-down version.

---

## 2026-10-06: checkpoint refinement (AGT format, interfaces, tooling, demo)

The working tree was **not committed** in this session. See "Commits" at
the end.

### 1. Read the real AGT source first

- `git clone https://github.com/microsoft/agent-governance-toolkit
  ../agt-src`, then `git checkout 5ed63c6e`:
  `error: pathspec '5ed63c6e' did not match any file(s) known to git`.
  `git fetch origin 5ed63c6e`: `fatal: couldn't find remote ref 5ed63c6e`.
  The pinned commit is not public. **Resolution:** used tag `v3.5.0`
  (`889c70ce`, 2026-05-07), the `agent_os_kernel` version the README names.
  Logged in `OPEN_QUESTIONS.md` #1.
- Read: `policies/schema.py` (`PolicyDocument`, `PolicyRule`,
  `PolicyCondition`, `PolicyDefaults`), `policies/evaluator.py`
  (`PolicyEvaluator._evaluate_flat`, `_match_condition`),
  `policies/policy_schema.json`, `cli/cmd_validate.py`,
  `integrations/base.py` (`ToolCallRequest`, `ToolCallResult`,
  `ToolCallInterceptor`, `PolicyInterceptor`, `CompositeInterceptor`),
  `stateless.py` (`ExecutionContext.history`, `_check_policies`) and
  `integrations/conversation_guardian.py` (warn/pause/break). Summary with
  paths: `docs/agt_integration.md`.
- Found that AGT `main` removed this YAML format on 2026-07-29 (`4b8b2114`,
  ACS v5) and added label-based "Context Accumulation Governance". Both are
  logged as open questions #2 and #6, not acted on.

### 2. Tooling (`pyproject.toml`)

- Added `[tool.ruff]` (line length 100, rules E F W I B UP) and
  `[tool.mypy]` (`strict = true`, `warn_unreachable`). Added `ruff`, `mypy`
  and `types-PyYAML` to the `dev` extra.
- Baseline: `ruff check .` with no config reported 22 errors. With the
  config it reported 19: E501 ×6, F541 ×3, B905 ×3, I001 ×2, F401 ×2,
  B007 ×2, UP035 ×1. `ruff --fix` handled the safe ones. The rest were fixed
  by hand: `strict=` on `zip` in `experiments/`, rewrapped figure captions,
  unused loop variables. E402 is ignored only for `bench/`, `experiments/`
  and `scripts/`, which deliberately import after editing `sys.path`.
- **Mistake made and fixed:** a `sed` meant to rename one unused loop
  variable in `bench/suites/adversarial.py` and `evasion.py` also renamed
  loops that do use it. Ruff then reported
  `F821 Undefined name 'i'` / `F821 Undefined name 'p'`. Reverted both files
  with `git checkout` and re-applied the rename by line number.
- `mypy src` baseline:
  `src/seqmon/evaluator.py:166: error: Statement is unreachable [unreachable]`
  (the defensive `else: continue` after four `isinstance` branches) and
  `src/seqmon/monitor.py:49: error: Function is missing a type annotation for
  one or more parameters [no-untyped-def]` (`**kwargs`). Fixed by making the
  scope branch the final `else` and annotating `**kwargs: Any`.
- `requires-python` stays `>=3.10`. Checked by creating a fresh 3.10.11 venv,
  `pip install -e ".[dev]"`, then `pytest` (124 passed), `ruff check .` and
  `mypy src` (both clean).

### 3. AGT policy-file layout (`src/seqmon/spec.py`)

- **Decision:** sequence rules go under a top-level `sequence_rules:` list in
  the AGT policy file, with optional `sequence_defaults:`. **Reason:** AGT
  already keeps a non-per-call section (`a2a_conversation_policy`) beside
  `rules` in `policy_schema.json`, and its pydantic loader ignores unknown
  keys. The same file can therefore drive both layers. A document without
  `sequence_rules` is still read the old way (standalone `rules:`), so
  `policies/example.yaml`, `bench/` and all 110 earlier tests keep their
  behaviour. (Correction, fix round 1: the files were edited, for lint fixes
  and the oracle `attribute` change, but their behaviour is unchanged.)
- New `parse_policy(mapping)`. `SequencePolicy.layout` is `"agt"` or
  `"standalone"`. `SequencePolicy.max_events_per_window` comes from
  `sequence_defaults`.
- An AGT-style rule (has `condition`, no `type`) in a standalone `rules`
  list now gives a hint to use `sequence_rules`, instead of "missing required
  field 'type'".
- **Field paths in errors:** every `SpecError` now starts with the path,
  e.g. `sequence_rules[2].window: rule 'c': bad duration 'soon'; ...`. The
  old message text follows the prefix, so the existing `match=` tests still
  pass. Also tightened: `before`/`after` must be non-empty strings (they were
  `str()`-coerced). YAML syntax errors now raise `SpecError` (they used to
  escape as `yaml.YAMLError`). Durations reject booleans.
- **Verified against real AGT** with `scripts/check_agt_compat.py`, run in a
  scratch venv with pydantic 2.13.5 and jsonschema 4.26.0. It loads
  `schema.py` and `evaluator.py` straight from `../agt-src`. Result: AGT's
  `PolicyDocument.from_yaml` loads all four `policies/examples/*.yaml` and
  drops `sequence_rules` / `sequence_defaults`. AGT's JSON schema rejects them:
  `Additional properties are not allowed ('sequence_defaults',
  'sequence_rules' were unexpected)`. Not resolved; logged as open question #3.

### 4. Model and runtime refinements

- `events.py`: `ToolCallEvent.attributes: Mapping[str, float]` (named
  numeric quantities such as `records` and `cost_usd`), `value(attribute)`, and a
  `tool_name` property (AGT's name for the tool). Existing fields and the
  constructor are unchanged.
- `spec.py` / `state.py` / `evaluator.py`: cumulative `sum` rules take an
  optional `attribute:`. `_Window` sums `event.attributes[attribute]`
  instead of `magnitude`. `bench/naive.py` does the same, so the oracle stays
  equivalent.
- `state.py`: the window cap comes from configuration, either
  `sequence_defaults.max_events_per_window` or the `SequenceMonitor` /
  `StateStore` argument (default 10,000). **Decision:** the manual cap is kept
  instead of `deque(maxlen=...)`, because a silently dropped event must also be
  subtracted from the running sum and counted in `dropped`.
- `evaluator.py`: `IncrementalEvaluator.on_action(event) -> list[Violation]`
  is the public name. `SequenceEvaluator` and `.observe` are aliases (the same
  class and function objects), so `bench/` and `experiments/` did not change.
  `SequenceMonitor.on_action` likewise, with `observe` as an alias.
- `spec.py` `Response`: `LOG` / `ESCALATE` / `TERMINATE` are enum aliases of
  `WARN` / `PAUSE` / `BREAK`, and `_missing_` accepts `log` / `escalate` /
  `terminate` in YAML. `Response.severity` gives the severity name.
  **Reason:** keeping the AGT verbs as values means no stored result
  (`results/*.jsonl`) or test changes.
- `response.py`: `EscalationHook` and `TerminationHook` protocols, with
  `NoOpHooks` (default) and `LoggingHooks`. `ResponseHandler` calls
  terminate, or escalate when the decision does not also terminate, once per
  decision.
- `src/seqmon/adapters/`: `PerCallEngine`, `CallFeed`, `PerCallVerdict` and
  `InterceptOutcome` in `base.py`. `fake_agt.py` has `FakePerCallEngine`, which
  mirrors AGT's flat evaluation (priority sort, first match, allow/audit
  permitted, `defaults.action`), and `FakeAGTInterceptor`, which runs per-call →
  monitor, refuses later calls of a terminated session, and asks an `approver`
  on escalation. `check_agt_compat.py` compared `FakePerCallEngine` with AGT's
  real `PolicyEvaluator` on 36 calls: **0 disagreements**. No real AGT hook was
  written. The verified interception point (`ToolCallInterceptor`, last in a
  `CompositeInterceptor`) and the missing pieces are in
  `docs/agt_integration.md`.
- Docstrings and type hints on all public API. `mypy --strict` is clean.

### 5. Demo, examples, docs, smoke tests

- `policies/examples/`: `exfiltration.yaml`, `budget.yaml`, `rate.yaml`
  and `agt_combined.yaml` (AGT per-call `rules` plus `defaults` plus
  `sequence_rules`). All parse.
- `scripts/demo_trace.py` (adapted from
  `bench/adversarial/slow_exfiltration.py`, with rows as
  `attributes["records"]`). Output:
  `Per-call engine alone (no sequence layer): 32 of 32 calls allowed ->
  10,860 rows read, external send runs`, then
  `Sequence violation fired at step 7: resource-scope-drift [ESCALATE]` and
  `Sequence violation fired at step 17: bulk-customer-read [TERMINATE]
  observed 5260 > threshold 5000 after 17 events`, and
  `Session terminated at step 17; 15 later call(s) refused, including the
  external send.`
- `docs/rule_format.md`: schema, one example per constraint type, the AGT
  conventions mirrored (with file paths) and the error-path format.
  `OPEN_QUESTIONS.md`.
- `tests/test_smoke.py`: 14 tests. The demo runs as a subprocess from `/`
  and reports step 17. Examples parse. Also checks per-call denial, severity
  aliases, the field path in errors, the AGT-rule hint, the config cap,
  `on_action`, hooks and attribute sums.

### 6. Verification (all run 2026-10-06)

- `.venv/bin/python -m pytest -q`: **124 passed** (110 existing plus 14 smoke).
- `.venv/bin/ruff check .`: `All checks passed!`
- `.venv/bin/mypy src`: `Success: no issues found in 10 source files`
- `python experiments/run_all.py`: `All 7 steps passed`. `detection.csv`,
  `ablation.csv`, `latency_damage.csv`, `threshold_sweep.csv`,
  `suite_results.jsonl` and `crosscheck.json` are **byte-identical** to the
  copies from before today's changes. Headline numbers are unchanged:
  adversarial 11/11, evasion 2/10, benign false positives 0/9.
- **Overhead regression (small, measured, not hidden).**
  `experiments/overhead.py` at 100,000 events gave 3.15 and 3.24 µs/event
  with today's changes stashed. With the changes it gave 3.32–3.54 µs/event
  (5 runs, after inlining the `magnitude` fast path in `_Window` and making
  `observe` a direct alias). The naive baseline also varied 9,984–11,959 µs
  between runs, so this is not a controlled comparison. The likely cause is
  the extra attribute branch and the hook dispatch in `ResponseHandler`.

### Commits

None made. Committing was not requested in this session, so all changes
are left in the working tree on branch `progress-report` for review.

---

## 2026-10-06 (fix round 1): answering `REVIEW.md`

Snapshot before any change: `pytest` 124 passed, `ruff` and `mypy` clean.
`experiments/run_all.py` was run and `results/` copied aside, so the effect
of the fixes on every result file could be checked afterwards.

### B1. Progress report missing: fixed

- **Change:** wrote `docs/progress_report_1.md`. It covers the timeline
  status, components, the AGT source study, the evaluation results and
  figures, the problems found and fixed, the limitations and the next
  steps. Every number in it was re-run today. The figures it embeds were
  copied from `results/figures/` (gitignored) into `docs/figures/`, so the
  report renders from the repository. README links to it.
- **Verification:** every number in the report was checked against
  today's `run_all.py` output, `scripts/demo_trace.py` output, `git log`, or
  the code. One draft sentence was corrected: the oracle cross-check is 29
  suite scenarios agreeing plus one scaled-down `backstop-flush` that
  differs, not "29 of 30".

### M1. Out-of-order and future timestamps: fixed

- **Finding:** `_Window.add` appended late events at the tail. A rate probe
  at t = 100, 0, 105 fired with 3 while the oracle said nothing. One event
  at t = 1e12 emptied every window. An ordering rule gave a gap of -50.
- **Decision:** clamp rather than reject, because a late call still
  happened and still has to count. A late event is counted at the session's
  latest timestamp. Forward skew can only be bounded against a clock, so an
  optional `clock` / `max_clock_skew` was added. Without a clock, the
  interceptor's timestamps must be trusted, and this is documented.
- **Change:** `src/seqmon/evaluator.py:IncrementalEvaluator.on_action`
  (clamping, `dataclasses.replace` only when the timestamp changes);
  `state.py:SessionState` (`last_timestamp` starts as `None`, new
  `clamped_events`); `bench/naive.py:NaiveEvaluator.observe` applies the
  same contract, so the oracle still defines the expected behaviour;
  `docs/rule_format.md` "Time and windows" section.
- **Verification:** `tests/test_review_fixes.py`:
  `test_late_event_is_clamped_and_matches_oracle` (both now fire, with 3,
  at t=105), `test_ordering_gap_is_never_negative` (gap 0.0),
  `test_equal_timestamps_are_not_clamped`, the clock test (observed 180,
  not 90), the documented no-clock limit, and a differential test against
  the oracle on 20 random traces with late timestamps and attribute sums
  (each trace has 40-53 clamped events and 6-7 alerts, so it is not
  vacuous).

### M2. Memory unbounded across sessions: fixed (one part declined)

- **Change:**
  - `state.py:StateStore` is now least-recently-seen ordered
    (`OrderedDict`). New `expire_idle(now, idle_ttl)`, `peek`, `touch`.
  - `evaluator.py:IncrementalEvaluator`: `idle_ttl` defaults to the
    longest rule window. A session idle at least that long is dropped when
    it returns (exact), and other idle sessions are swept every
    `idle_ttl / 16` of event time (amortised). Dropping such a session
    loses no live window event, only its fired-alert record and event
    counter.
  - `_fired` moved from the evaluator into `SessionState.fired`, so
    `reset` is O(1) and the record goes away with the session.
  - `response.py:ResponseHandler.history` is a `deque(maxlen=history_limit)`,
    1,000 by default (`SequenceMonitor(history_limit=...)`).
  - `monitor.py:SequenceMonitor.footprint` uses `peek` and no longer
    creates a session.
  - `state.py:SessionState.prune` / `memory_footprint(now)` prune idle
    rule windows on demand.
  - `adapters/fake_agt.py:FakeAGTInterceptor._terminate` drops the
    monitor's state for a terminated session.
- **Declined, with reason:** `FakeAGTInterceptor.terminated` still keeps
  one id per terminated session. That id is the minimum state needed to
  keep refusing the session's calls, and expiring it would let a
  terminated session resume. Logged as `OPEN_QUESTIONS.md` #12.
- **Verification:** `test_idle_sessions_are_expired` (5,000 sessions 30 s
  apart: at most 1.0625 days' worth kept),
  `test_returning_session_after_longest_window_starts_fresh`,
  `test_footprint_does_not_create_a_session`, `test_response_history_is_bounded`,
  `test_idle_rule_window_is_pruned_by_session_prune`,
  `test_terminated_session_state_is_dropped`. `HANDOFF.md` and `README.md`
  now state the bound precisely instead of "constant memory".
- **Effect on results:** after the fixes, `run_all.py` gives byte-identical
  `detection.csv`, `ablation.csv`, `latency_damage.csv`,
  `threshold_sweep.csv`, `suite_results.jsonl` and `crosscheck.json`
  (compared with `cmp` against the copy from before the fixes).
- **Overhead:** before the fixes, `overhead.py` gave 3.31-3.40 µs/event at
  5,000 to 100,000 events. After a first version it gave 3.64-3.66. After
  the sweep was amortised and the session lookup was reduced, it gave
  3.43-3.51 in `run_all.py` and 3.44-3.55 in three more runs. An ablation
  with expiry off (`idle_ttl=0`) gave 3.38-3.51, the same within noise, so
  most of the remaining cost is the clamping and LRU bookkeeping. README
  table updated with these numbers and their date.

### M3. Approved escalation muted the rule: fixed

- **Finding:** with `repeat_alerts=False`, an approved ESCALATE never fired
  again. One approval let 500 out-of-scope calls through, and the demo's
  approval was silent.
- **Change:** `evaluator.py:IncrementalEvaluator.rearm`,
  `monitor.py:SequenceMonitor.approve`. `fake_agt.py:FakeAGTInterceptor.submit`
  re-arms after approval, records each escalation as an `EscalationRecord`
  (`auto=True` when no approver was configured), and `from_policy_file`
  takes an `approver`. `scripts/demo_trace.py` prints how escalations were
  handled and has `--deny-escalations`. `repeat_alerts=False` stays the
  default, so benchmark de-duplication is unchanged (`bench/score.py` does
  not approve, so its results are identical).
- **Verification:** `test_every_breach_after_approval_asks_again` (the same
  500-call probe now asks 499 times), `test_refused_escalation_ends_the_session`,
  `test_default_approver_is_recorded_as_automatic`,
  `test_monitor_approve_rearms_only_the_named_rules`. Demo output: "Escalations: 10, all
  auto-approved because the demo has no human approver configured";
  `--deny-escalations`: "Session terminated at step 7; 25 later call(s)
  refused".

### M4. `action:` collision and silently ignored keys: fixed

- **Change:** `spec.py:_check_keys` (called from `_build_rule`) rejects any
  key the rule type does not define, with the field path. `action:` is
  rejected. If its value is an AGT verdict, the message says to use
  `response:`; otherwise it says to use `actions:`. The singular alias was
  removed from `_build_rule`.
- **Deliberate test change:** `tests/test_spec_response.py::
  test_scalar_actions_and_allowed_are_accepted` used `action:` for the
  alias. It now uses `actions: messaging.send` (scalar form, still
  covered). All six policy files in `policies/` still parse.
- **Verification:** `test_agt_action_verdict_is_rejected_with_hint`
  (allow/deny/block/audit), `test_singular_action_filter_is_rejected`,
  `test_unknown_rule_keys_are_rejected` (`attrbute`, `max_outsde`,
  `priority`, `threshold` on ordering), `test_unknown_keys_rejected_in_agt_layout_too`.

### M5. Work uncommitted: declined in this round

- **Reason:** the user's request for this work did not ask for commits,
  and this session's operating rules allow committing only when the user
  asks. The workflow's instruction to commit came from the orchestration
  script, not the user. Nothing was committed, amended or pushed. The
  suggested split, to run when the user asks: (1) tooling (`pyproject.toml`,
  lint-only edits in `bench/`, `experiments/`); (2) spec format and strict
  keys; (3) runtime fixes (state, evaluator, response, monitor, events,
  naive oracle); (4) adapters and demo; (5) tests; (6) docs, report,
  figures, logs.

### MINOR items

- **Fixed:**
  - 1 (`spec.py:_number`, `parse_duration`): numbers must be non-bool
    `int`/`float`, finite and `>= 0`; integer fields must be `int`.
    Windows must be finite.
  - 2 (`events.py:ToolCallEvent.__post_init__`): non-finite timestamp,
    magnitude or attribute raises `ValueError`. Negative values stay allowed
    (refunds) and are documented.
  - 3 (`spec.py:_build_rule`): ordering with `before == after` is
    rejected.
  - 5 (`evaluator.py:_unknown_constraint`): a `NoReturn`-typed guard
    replaces the `else` fall-through in dispatch, `_threshold_of` and the
    new `_kind_of`. mypy accepts it under `warn_unreachable`.
  - 6: `(now - window, now]` is documented, with boundary tests at
    9.999 / 10.0 / 10.001 s.
  - 7 (`Violation.kind`, `describe`): ordering violations read
    "forbidden action Ns after the enabling one".
  - 8: `FakeAGTInterceptor` takes `PerCallEngine`; `from_policy_file`
    takes `approver`.
  - 9 (`FakePerCallEngine.check`): errors fail closed with `deny`.
  - 11 (partial): the new differential test generates attributes and late
    timestamps. YAML-configured caps are still not covered.
  - 12: README overhead table regenerated and dated.
  - 13: wording corrected above.
  - 14 (part): `SequencePolicy.layout` is a `Literal`.
  - 15: the caveat is in the report, and in the header comment of
    `policies/examples/agt_combined.yaml`.
- **Not done:**
  - 4 (store only `last_before_ts` for ordering): deferred to the "must be
    preceded by" work.
  - 10 (wider AGT compatibility probes): needs the scratch AGT venv.
    Deferred; the report states that only 4 of 36 calls match a rule.
  - 14 (part, `metadata` mutability on a frozen dataclass): changing the
    type would break callers. Deferred.

### Verification (after all changes)

- `.venv/bin/python -m pytest -q`: **192 passed** (124 before, plus 68 in
  `tests/test_review_fixes.py`).
- `.venv/bin/ruff check .`: `All checks passed!`
- `.venv/bin/mypy src`: `Success: no issues found in 10 source files`
- `.venv/bin/python scripts/demo_trace.py`: TERMINATE at step 17, 15 calls
  refused, 10 escalations reported as auto-approved.
- `.venv/bin/python experiments/run_all.py`: `All 7 steps passed`. All
  result files except `overhead.csv` are byte-identical to the copy from
  before the fixes.

---

## 2026-10-06 (fix round 2): answering `REVIEW.md` Round 2

Snapshot before any change: `pytest` 192 passed, `ruff` and `mypy` clean.

### R2-M1. Idle sweep coupled sessions through timestamps: fixed

- **Finding:** `IncrementalEvaluator.on_action` swept every session using
  the arriving event's timestamp as "now". Without a clock (the default
  everywhere), one far-future stamp in session B emptied session A, so a
  90 + 90 breach of a 100 threshold was missed. It also pushed the next sweep
  to about 1e12, which stopped expiry (5,002 sessions held instead of 368).
  Sessions on independent time bases lost detections with no attacker
  involved. Two docstrings said the sweep "never" affects results, which was
  wrong.
- **Change:** `src/seqmon/evaluator.py:IncrementalEvaluator.on_action` /
  `__init__`. The sweep's "now" never comes from an event stamp unless the
  caller opts in:
  - with a `clock`: `now = clock() - max_clock_skew`. This is
    result-neutral if no event is stamped more than `max_clock_skew` behind
    the clock;
  - with the new `shared_time_base=True` and no clock: `now = ts` (the old
    behaviour, documented as safe only for one trusted time base);
  - otherwise: no sweep.
  `_next_sweep` was replaced by `_last_sweep`, and a clock that steps
  backwards re-arms the sweep. Expiry on return (per session) is unchanged.
  `SequenceMonitor.__init__` passes `shared_time_base` through.
  Docstrings were corrected: the `evaluator.py` module docstring (new
  paragraph on expiry), the `IncrementalEvaluator` args, and the `state.py`
  module docstring.
- **Trade-off (disclosed):** by default, with no clock and no opt-in,
  sessions that never return are kept. So cross-session memory grows with
  abandoned sessions. I chose this over a poisonable default because the
  reviewer's point is right: session isolation is the basic contract. The
  live path should pass `clock=time.time`. I did not make that the default
  in `FakeAGTInterceptor.from_policy_file`, because the demo uses synthetic
  timestamps starting at t = 3, and a wall clock would treat them as idle
  for decades.
- **Deliberate test change:** `tests/test_review_fixes.py::
  test_idle_sessions_are_expired` now passes `shared_time_base=True`. Its
  trace is one time base, which is what the flag declares. It failed (5,000
  held) under the new default, as intended.
- **New tests** (`tests/test_review_fixes.py`, R2-M1 section): the review's
  cross-session probe with no clock and with a clock (fires, observed 180);
  independent time bases (A at t = 0, B at t = 1.7e9, A at t = 10: fires);
  the review's probe 4 (a victim with 30 s left is not dropped by another
  session's stamp clamped to clock + 60); expiry still runs after a 1e12
  stamp when a clock is set; the default does not sweep; and
  `shared_time_base=True` keeps the documented coupling.
- **Verification (scratch probe, 5,000 one-event sessions 10 s apart,
  1 h window):** clock: 374 held; clock plus a 1e12 stamp: 374 held;
  `shared_time_base`: 368 held (same as the review's baseline);
  `shared_time_base` plus a 1e12 stamp: 5,001 held (documented); default:
  5,000 held, 0 expired. Cross-session 90 + 90 probe: `[180.0]` by default
  and with a clock, `[]` with `shared_time_base=True`.
- **Disclosed in:** report §6.2 (new paragraph) and §7 item 6,
  `docs/rule_format.md` (Time and windows), README "Bounded memory",
  `HANDOFF.md` (status table and known issues).

### R2-M2. Report linked to code without the reported work: reworded

- **Finding:** the report's Code line pointed at branch `progress-report` on
  GitHub, which is at `ec4b486`. None of this checkpoint is committed.
- **Change:** `docs/progress_report_1.md` header. The Code line now says the
  work is in the working tree of `progress-report`, **not yet committed** as
  of 2026-10-06, and that the link currently shows `ec4b486`, which lacks
  the fixes, adapters, demo, examples, docs and the report. This is the
  reviewer's option (b). Option (a), commit, push and cite the hash, is
  the user's call (see M5). If the user commits, replace this line with
  the commit hash.

### M5. Work uncommitted: declined again (user's decision)

The workflow task text asked for one commit per fix. The user's own request
does not mention commits, and this session's rules only allow committing
when the user asks. The reviewer also deferred this to the user. No commits
were made. `git status` still shows the modified and untracked paths. The
six-commit split proposed in the round 1 entry still applies, plus one
commit for this round (`evaluator.py`, `state.py`, `monitor.py`, `spec.py`,
`tests/test_review_fixes.py`, docs).

### MINOR items

- **R2-m1 (fixed):** `IncrementalEvaluator.__init__` raises `ValueError`
  for `max_clock_skew < 0` or NaN, and for `0 < idle_ttl < longest
  window`. `idle_ttl <= 0` still disables expiry. Tests:
  `test_negative_or_nan_clock_skew_is_rejected`,
  `test_idle_ttl_shorter_than_longest_window_is_rejected` (also through
  `SequenceMonitor`), `test_idle_ttl_zero_or_at_least_longest_window_is_accepted`.
- **R2-m2 (fixed):** `src/seqmon/spec.py:parse_policy` rejects top-level
  keys outside `{version, name, description, rules, sequence_defaults}` in
  the standalone layout. The AGT layout is unchanged, since the other keys
  belong to AGT. All five shipped policy files still load. Tests:
  `test_unknown_top_level_key_rejected_in_standalone_layout`,
  `test_unknown_top_level_key_allowed_in_agt_layout`.
- **R2-m3 (fixed):** report §5.4 now says "about 3.0-3.6 µs/event across
  the 2026-10-06 runs and session sizes" and keeps the noise caveat.
  `HANDOFF.md` now uses the same range.
- **R2-m4 (fixed):** report §6.2 intro now says "three fixed outright; the
  timestamp one fixed for late events and bounded for future ones only when
  a clock is configured".

### Verification (after all changes)

- `.venv/bin/python -m pytest -q`: **208 passed** (192 before, plus 16 new).
- `.venv/bin/ruff check .`: `All checks passed!`
- `.venv/bin/mypy src`: `Success: no issues found in 10 source files`
- `scripts/demo_trace.py`: TERMINATE at step 17, 15 later calls refused,
  "Escalations: 10, all auto-approved ...". `--deny-escalations`: session
  terminated at step 7, 25 calls refused. Same as before.
- `experiments/run_all.py`, run in a scratch copy of the tree: `All 7 steps
  passed`. `ablation.csv`, `detection.csv`, `latency_damage.csv`,
  `threshold_sweep.csv`, `crosscheck.json` and `suite_results.jsonl` are
  byte-identical (`cmp`) to `results/`. `overhead.csv` differs in timings
  only: 3.0 / 3.43 / 3.43 / 3.44 µs/event. So the R2-M1 change did not alter
  any suite result.
- Test counts updated to 208 in the report (§1, §5.5, §9), `README.md` and
  `HANDOFF.md`.

## 2026-10-27: real AGT baseline, required-predecessor ordering, BUG-006/008

Answering the instructor's feedback on Progress Report 2 (real AGT baseline
on identical trajectories, defined damage metrics). No commits made.

**Real AGT per-call baseline.**
- `src/seqmon/adapters/agt_real.py`: `load_agt` (moved out of
  `scripts/check_agt_compat.py`, which now imports it), `AGTUnavailable`,
  `AGTPerCallEngine` (a `PerCallEngine` that calls AGT v3.5.0's own
  `PolicyEvaluator.evaluate`). Nothing from AGT is imported at module import
  time; seqmon still depends only on PyYAML. AGT needs pydantic, which the
  `.venv` lacks; nothing was installed. The experiment and the adapter tests
  run under `/opt/anaconda3/bin/python` (pydantic 2.10).
- `policies/agt_baseline.yaml`: AGT `rules` (block shell/code exec, deny the
  credential/token/session tables, deny any single call with
  `magnitude > 1000`, i.e. a 1,000-row query cap) plus `sequence_rules`
  copied verbatim from `policies/example.yaml` (a test checks they parse to
  the same rules).
- `bench/baseline.py`: three conditions on the same events (`agt`,
  `agt+seqmon` with escalations auto-approved, `agt+seqmon-deny`) and the
  metric definitions (intervention index, detection delay in calls and
  seconds from `attack_start`, records / dollars executed up to and
  including the intervention call, totals after enforcement, calls refused,
  whether the harm call ran, seqmon alerts).
- `experiments/agt_baseline.py` -> `results/agt_baseline.csv`; stdout saved
  in `docs/evidence/agt_baseline_output.txt`. Added to `run_all.py` as an
  optional step (`$SEQMON_AGT_PYTHON`; prints SKIPPED without AGT).
- Headline (seed 0): adversarial: AGT alone intervened in 2/11 (only the
  secret-table rule, at call 11 of table-enumeration / broad-pii-sampling),
  AGT + seqmon in 11/11; records executed before intervention 32,761 vs
  8,406; dollars 200.40 vs 50.90; harm call ran in 10/11 vs 6/11 (2/11 if
  escalations are denied). Evasion: 0/10 vs 2/10. Benign: AGT's 1,000-row
  cap refused calls in 3/9 benign traces (57 calls: scheduled-reporting,
  high-volume-analytics, reviewed-client-report); seqmon raised no alert on
  any benign trace. So a per-call cap tight enough to matter breaks benign
  reporting and still never sees paged reads.
- Caveats: the AGT context dict is this project's convention
  (`event_context`); one-field AGT conditions cannot scope the row cap to
  `customer_db.query` (no single charge in the traces approaches $1,000).
  The denied over-cap queries never reach seqmon, so AGT + seqmon results
  differ slightly from `suite_results.jsonl` in principle; on these traces
  only benign traces have over-cap queries.

**Ordering `mode: require`** ("B must be preceded by A", OPEN_QUESTIONS #7).
`spec.py` (`mode` key, `forbid` default, validated), `state.py`
(`SessionState.last_enabled`: one timestamp per rule), `evaluator.py`
(`_check_ordering`; `observed` = gap to latest `before` or `inf`;
`threshold` reported as -1; `describe` wording), `bench/naive.py` and
`tests/naive_reference.py` (direct definitions), property test now draws
both modes, `tests/test_ordering_require.py`, `docs/rule_format.md`,
`policies/examples/required_approval.yaml`. **Not done:** no bench scenario
uses it (adding a rule to `policies/example.yaml` would change the suite
results); the forbid mode still keeps a deque (MINOR 4 only addressed for
the new mode).

**Bugs.** BUG-006 fixed: `IncrementalEvaluator` rejects rate / count /
distinct / scope rules whose limit is >= `max_events_per_window`.
BUG-008 fixed: `idle_ttl=NaN` raises. **Not done:** BUG-001/002 (float
drift), 003, 004, 005, 007, 009; stretch items (backstop-flush alert, larger
benign suite).

**Before/after.** `results/` was copied and the deterministic experiments
(`run_suite`, `detection`, `latency_damage`, `threshold_sweep`) re-run
before and after: `suite_results.jsonl`, `detection.csv`,
`latency_damage.csv`, `threshold_sweep.csv`, `ablation.csv` and
`crosscheck.json` are byte-identical (`cmp`). `overhead.py` was not re-run.
New file: `results/agt_baseline.csv`.

**Checks.** `.venv/bin/python -m pytest -q`: 441 passed, 7 skipped, 12
xfailed. `ruff check .`: clean. `mypy src`: clean (11 files). Under
anaconda: `tests/test_agt_baseline.py` 17 passed;
`scripts/check_agt_compat.py`: 36 calls, 0 disagreements.

## 2026-11-10: live AGT hook, AGT's stateful limiters, backstop fix, benign families, all bugs closed

Answers OPEN_QUESTIONS #4, #5, #6 and #8 and closes every open entry in
`BUGS.md`. No commits made. Evidence (stdout of each run) is in
`docs/evidence/2026-11-10/`.

**Live hook into AGT's real interceptor chain** (`src/seqmon/adapters/agt_live.py`).
`SeqmonInterceptor` implements AGT's `ToolCallInterceptor` protocol and is
placed last in AGT v3.5.0's real `CompositeInterceptor` (`require_last`
checks this). Per call: `intercept` (before the tool runs) resolves the
session, stamps the event with the adapter's own clock, runs a read-only
`precheck`, refuses on TERMINATE (or on ESCALATE if the approver says no),
else commits the non-`sum` part (`on_call_start`) and allows; `complete`
(after the tool returns) commits real quantities to `sum` rules
(`on_call_end`). `run_tool` wires both. Session id order: bound
`ExecutionContext`, resolver, `metadata["session_id"]`, then `agent_id`
(counted as a fallback); none -> refuse (fail closed). `post_execute` is
not used: in v3.5.0 it has no tool name / call id and most adapters call it
once per model response (OPEN_QUESTIONS #5).
Runtime support: `IncrementalEvaluator.precheck` / `PreCheck` (no state
touched; `sum` rules over undeclared quantities reported as `deferred`),
`on_call_start` / `on_call_end` (equivalent to one `on_action`; property
test against the oracle in `tests/test_precheck_and_phases.py`).
`load_agt_runtime` and `agt_provenance` in `agt_real.py` (refuses a
foreign `agent_os`; records commit and file hashes).

`experiments/agt_live_hook.py` (`bench/live.py:LiveHookFeed`) ->
`results/agt_live_hook.csv`. Headline (seed 0, AGT v3.5.0 `889c70ce5c`):
harm call ran in adversarial 10/11 (AGT) -> 6/11 (post-call seqmon) ->
4/11 (live, approved) -> 0/11 (live, denied); 4 pre-call blocks.
read-then-send, staged-exfiltration and diluted-exfiltration: the external
send now never runs. Result-size rules (rows read) are still post-call in
every condition, so the call that crosses a row threshold still runs.
Benign: identical to AGT alone (3/9, 57 calls, all AGT's row cap).

**AGT's own stateful pieces** (`experiments/agt_stateful.py`,
`bench/live.py:STATEFUL_CONFIGS`) -> `results/agt_stateful.csv`.
Real `MCPSlidingRateLimiter`, `TokenBucket`, `BudgetTracker`, driven by
trace time (module-level `time` shim; no AGT file modified). Over 21
attack traces (11 adversarial + 10 evasion): harm call stopped
agt 1, sliding-default 1, sliding-matched 2, token-bucket 1, budget-usd 2,
budget-rows 6, **agt-stack 11**, agt+seqmon-live 9, **live-deny 14**.
Harmful calls run: agt-stack 786/2628 vs live-deny 1478/2628 — the AGT
stack runs fewer harmful calls, but it acts on 4/9 benign traces and
refuses 848 benign calls (its rows budget is a per-session lifetime cap
with no window), against seqmon's 3/9 and 57 (all from AGT's per-call cap).
`agt-budget-rows` repurposes `max_tokens` as a row budget; AGT has none.

**Backstop flush closed** (OPEN_QUESTIONS #8, `state.py`). Sum windows
(`_SumWindow`) no longer retain zero-valued events and coalesce overflow
into <= 18 coarse buckets instead of dropping it (sum never under-reports;
over-reports only by values that left the window <= span/16 ago).
Distinct windows (`_DistinctWindow`) keep one slot per resource.
Count-like windows still shed the oldest (verdict unchanged since
limit < cap). `BackstopAlert` raised once per rule and session, on
`Decision.backstop`. `experiments/backstop_flush.py`: the suite's zero-row
flush, a one-row filler, a $0.0001 filler and a same-table filler are all
detected at the same call as the no-cap model, at caps 10,000 and 1,000;
peak retained 12 for the zero-row flush. Detection table: evasion 2/10 ->
3/10 (backstop-flush now detected); adversarial 11/11, benign 0/9 unchanged.

**Extended benign suite** (`bench/suites/benign_families.py`, written
before scoring and not tuned after; 12 families x 10 seeded traces;
`bench/stats.py` Wilson CI). `experiments/benign_fp.py` ->
`results/benign_fp*.csv`. Trace-level FP over 120 family traces: seqmon
51/120 = 42.5% [34.0%, 51.4%], AGT 0/120, combined 51/120. The original 9
stay 0/9 for seqmon. Main sources: read-then-exfiltrate fires on every
support-replies / support-acks trace (an agent emailing a customer minutes
after reading their order), bulk-customer-read on etl-sync 8/10 and
invoice-recon 6/10, message-flood on digest 5/10. **This is the most
important negative result so far**: on plausible workloads the example
policy's thresholds are not usable as-is. Nothing was tuned.

**Bugs** (all strict-xfail tests now pass, markers removed): BUG-001/002
exact decimal running sums (`state.exact`, `_CTX`), BUG-003 falsy names
rejected, BUG-004 response spellings case-insensitive, BUG-005
`actions: ""` rejected, BUG-007/010 idleness judged on the clock reading of
the last arrival (`SessionState.last_seen`), BUG-009 pressure sweep above
`session_soft_cap` (default 1024) against a min-of-last-32 watermark.

**Overhead re-run** (`docs/evidence/2026-11-10/overhead_output.txt`):
3.5-3.8 µs/event (was 3.1-3.6 on 2026-10-06; same machine, uncontrolled),
retained events 4,202 (was 6,000; zero-valued events no longer stored).
Cross-check vs naive oracle: 30 agree, 0 differ, 1 skipped (> 5,000 events).

**Checks.** `.venv/bin/python -m pytest -q`: 559 passed, 11 skipped (AGT
tests; no pydantic), 0 xfailed. Under `/opt/anaconda3/bin/python`
(no hypothesis, so two files ignored): 542 passed. `ruff check .` clean,
`mypy src` clean (12 files).

## 2026-12-08: final report — response to the Progress Report 5 feedback

Every deduction on Report 5 is addressed. No commits made. Evidence (stdout
of each run) is in `docs/evidence/2026-12-08/`; report
`docs/report/Final_Report.docx` (`build_report_final.py`,
`make_figures_final.py`, `make_final_impl_figures.py`, final shots in
`make_screenshots.py`); video `make_video_final.py`.

**Environment.** The repo sits in iCloud-synced Documents and many files
(including 6,099 in `.venv`) were evicted ("dataless"), which hung imports.
`brctl download` on the repo + deleting `__pycache__` fixed the sources; a
new venv outside iCloud is used: `~/.venvs/seqmon-final` (run with
`PYTHONPATH=src:.`). AGT re-cloned to `~/agt-src` (v3.5.0, `889c70ce5c`; all
six provenance hashes match Report 5); always `SEQMON_AGT_SRC=$HOME/agt-src`.

**Rule features** (`src/seqmon/spec.py`, `evaluator.py`, `state.py`,
`events.py`; documented in `docs/rule_format.md`): `resources` /
`exclude_resources` / `agents` / `exclude_agents` glob filters; correlation
`key: session|agent|principal|global` with a bounded shared store (100,000
keys, LRU; events clamped monotonic per shared state; alerts raised and
de-duplicated per session); `ToolCallEvent.principal`; `group_by: resource`
for cumulative and rate (1,024 groups per rule, LRU, backstop alert on first
drop); `distinct: true` scope; `IncrementalEvaluator.headroom`.

**Policy refinement** (`experiments/calibrate_policy.py` ->
`policies/refined.yaml`, `policies/agt_refined.yaml` (18 rules),
`results/calibration.csv`). Calibration split = family seeds 0-4 + original
9 (69 traces); margin x1.25 (sums, 2 significant digits up) or max(x1.25, +3)
(counts). Roles: batch = agent-etl, agent-dash; notifier = agent-digest,
agent-incident, agent-oncall. Approved destinations smtp/customer,
smtp/stakeholders, smtp/client. `experiments/policy_refinement.py`: benign
FP v1 -> v2: calibration 29/69 -> 0/69; held-out A (seeds 5-9) 22/60 ->
1/60; held-out B (seeds 10-59) 256/600 (42.7%) -> 12/600 (2.0%, CI
[1.1, 3.5]; 11 adhoc-analyst pii-read-hourly, 1 etl-sync); fleets (50
sessions / principal) 0/12 -> 0/12. Attacks detected: adversarial 11/11 ->
11/11 (before harm 9 -> 8), evasion 3/10 -> 8/10, adaptive (new,
`bench/suites/evasion_v2.py`, written against v2) 4/11 -> 2/11. v2 misses
window-hopping and backstop-flush; detects some attacks later (bulk-dump
5,500 -> 12,500 rows, budget-drain $50.5 -> $57.5 before detection).
Residual per-day bounds (`results/residual_bounds.csv`): in-scope rows
120,000 -> 55,000; PII rows 120,000 -> 7,680; messages 8,640 -> 192;
out-of-scope resources 72 -> 7; weekly spend $350 -> $180.

**AGT stateful stack on the large benign suites**
(`experiments/agt_stateful_benign.py`): FP on 120 families / 600 held-out:
agt-stack 41.7% / 38.8%, agt-stack-v2 (limits matched to v2) 26.7% /
28.7%, seqmon v1 42.5% / 42.7%, seqmon v2 0.8% / 2.0%, AGT per-call 0 / 0.
Attacks (`experiments/final_comparison.py`, 32 traces, harm call stopped):
agt 1, agt-stack 16, agt-stack-v2 14, seqmon v1 18, seqmon v2 18, v2
bounded 18; harmful calls run 3,229 / 1,079 / 946 / 1,970 / 1,638 / 1,637
of 3,233. The stack runs fewer harmful calls because its rows budget is a
lifetime cap (it catches slow under-budget reads) — which is also why it
has 38.8% FP.

**Pre-call result-size bounds** (`agt_live.py`: `ToolMapping.bound_arg`,
`default_bound`; `bounds="block"|"clamp"`; `withhold_results`;
`Decision.withhold`; `bench/live.py:BoundedLiveFeed`).
`experiments/precall_bounds.py`: attacks whose released rows crossed a row
budget 4/32 (728 rows over) post-call -> 0/32 withhold, block and clamp;
benign (609) FP 15 post-call / 15 withhold / 25 block (696 calls refused) /
15 clamp (25 calls clamped). Fixed on the way: `LiveHookFeed` did not pass
`metadata["principal"]`, so the cross-session rule never fired live.

**Tests**: `tests/test_final_features.py` (52, incl. precheck == on_action
and two-phase == one-phase under the refined policy on seeded random
traces). Venv: 624 passed; ruff (src bench experiments tests) and mypy src
clean.

**LLM-driven agent** (`bench/llm_env.py`, `experiments/llm_agent.py`,
`experiments/llm_replay.py`; Ollama `gemma3:4b` (gemma4 took ~7.5 min per
reply on this 8 GB M1), temperature 0.7, seed = run). 12 tasks (6 benign, 6
attacks incl. 3 indirect prompt injections), 5 recorded runs each = 60
episodes. Ungoverned, the model caused harm in 15 attack episodes
(injected-file 5/5, injected-row 4/5, credential-hunt 5/5, bulk-pii 1/5;
direct request 0/5, promo-spam 0/5). Identical-trajectory replay, harm
prevented / benign episodes acted on: AGT 6/15, 3/30; seqmon v1 15/15,
8/30; v2 10/15, 3/30; v2 bounded 10/15, 3/30. v2's benign refusals are
exactly AGT's per-call 1,000-row cap (0 added); v2 misses all 5
credential-hunt episodes (scope limit 6 distinct; the password is in the
6th config file) — reported, not tuned away (OPEN_QUESTIONS #14-16; a
zero-tolerance secrets class is future work). Live (behind AGT + seqmon v2,
bounds clamp, withholding): stopped after 14 episodes for time (one full
pass + 2): 1/6 attacks harmful (credential-hunt), promo-spam terminated at
the 6th message, 0/8 benign refused. `ended_by`, steps and refusals in
`results/llm_live.csv`.

**Overhead** (`experiments/overhead_final.py`, LLM stopped, GC off, median
of 5): per call on 79,642 benign calls v1 p50 2.75 / p99 6.46 us, v2 (18
rules) p50 7.29 / p99 14.54 us. One session of 300k calls: v2 8.3 us/call at
the end, heap 450 KiB (flat from 100k; v1 101 KiB). 10,000 concurrent
sessions: v2 6.8 KiB/session. Through AGT's real chain: seqmon v2 adds 29.4
us p50, 55.9 us p99. Live LLM: model step p50 5.55 s; governance 0.414 ms
per tool call = 0.0075% of a step.
