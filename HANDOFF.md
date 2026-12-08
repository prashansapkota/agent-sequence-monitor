# Handoff: state of seqmon at Progress Report 1 (2026-10-06)

> **Update 2026-12-08: final report** (see the `WORKLOG.md` entry of that
> date). Report: `docs/report/Final_Report.docx` (`build_report_final.py`;
> figures `make_figures_final.py`, `make_final_impl_figures.py`, shots in
> `make_screenshots.py`; video `make_video_final.py`). New: rule filters,
> correlation keys (cross-session), per-resource groups, distinct scope
> (`docs/rule_format.md`); refined calibrated policy `policies/refined.yaml`
> (held-out FP 42.7% -> 2.0%); pre-call result-size bounds + withholding in
> the live hook (`docs/agt_integration.md`); LLM-driven agent
> (`bench/llm_env.py`, `experiments/llm_agent.py`, `llm_replay.py`; Ollama
> `gemma3:4b`); AGT stateful stack on 120 + 600 benign traces; overhead
> after the changes. Environment: the repo's `.venv` was evicted by iCloud —
> use `~/.venvs/seqmon-final` with `PYTHONPATH=src:.`; AGT checkout is
> `~/agt-src` (set `SEQMON_AGT_SRC`). Open items: `OPEN_QUESTIONS.md` 14-16.
>
> ```bash
> export SEQMON_AGT_SRC=$HOME/agt-src PYTHONPATH=src:.
> ~/.venvs/seqmon-final/bin/python experiments/calibrate_policy.py
> /opt/anaconda3/bin/python experiments/policy_refinement.py
> /opt/anaconda3/bin/python experiments/agt_stateful_benign.py
> /opt/anaconda3/bin/python experiments/final_comparison.py
> /opt/anaconda3/bin/python experiments/precall_bounds.py
> /opt/anaconda3/bin/python experiments/llm_agent.py record --runs 5   # needs `ollama serve`
> /opt/anaconda3/bin/python experiments/llm_agent.py live --runs 3
> /opt/anaconda3/bin/python experiments/llm_replay.py
> /opt/anaconda3/bin/python experiments/overhead_final.py
> ```

> **Update 2026-11-10** (see the `WORKLOG.md` entry of that date). Report:
> `docs/report/Progress_Report_5.docx` (`build_report_5.py`, `make_figures_5.py`,
> new shots in `make_screenshots.py`). New:
> live hook into AGT's real `CompositeInterceptor`
> (`seqmon.adapters.SeqmonInterceptor`, pre-call check, `experiments/agt_live_hook.py`);
> comparison with AGT's own `MCPSlidingRateLimiter` / `TokenBucket` /
> `BudgetTracker` (`experiments/agt_stateful.py`); backstop flush closed
> (`experiments/backstop_flush.py`); 120-trace benign family suite with
> Wilson CIs (`experiments/benign_fp.py`: **seqmon 42.5% trace-level FP**);
> BUG-001..010 all fixed. Counts: `pytest -q` -> 559 passed, 11 skipped,
> 0 xfailed. Still open: cross-session correlation, ACS v5 target, schema
> rejection of `sequence_rules`, LLM-driven agent, threshold tuning for the
> benign families. Items 1, 2, 5 and "backstop can be flushed" /
> "detection never before the tripping call" below are superseded.
>
> ```bash
> /opt/anaconda3/bin/python experiments/agt_live_hook.py
> /opt/anaconda3/bin/python experiments/agt_stateful.py
> .venv/bin/python experiments/backstop_flush.py
> /opt/anaconda3/bin/python experiments/benign_fp.py
> ```

> **Update 2026-10-27** (see the `WORKLOG.md` entry of that date). New: a
> real AGT per-call baseline (`seqmon.adapters.AGTPerCallEngine`,
> `policies/agt_baseline.yaml`, `experiments/agt_baseline.py`,
> `results/agt_baseline.csv`, `docs/evidence/agt_baseline_output.txt`);
> ordering `mode: require` ("B must be preceded by A"); BUG-006 and
> BUG-008 fixed. Counts now: `pytest -q` -> 441 passed, 7 skipped (the
> real-AGT adapter tests; they pass under an interpreter with pydantic),
> 12 xfailed. Still open: BUG-001/002 (float drift), 003/004/005/007/009,
> backstop-flush alerting, larger benign suite, live AGT interceptor hook.
>
> ```bash
> /opt/anaconda3/bin/python experiments/agt_baseline.py   # real AGT vs AGT+seqmon
> /opt/anaconda3/bin/python -m pytest -q -p no:cacheprovider tests/test_agt_baseline.py  # 17 passed
> ```

**The progress report is `docs/progress_report_1.md`.** Read with
`WORKLOG.md` (history, with dates; the two fix rounds answering `REVIEW.md`
are the last entries), `OPEN_QUESTIONS.md`, `docs/rule_format.md` and
`docs/agt_integration.md`.

## How to check everything in 1 minute

```bash
.venv/bin/python -m pytest -q          # 208 passed
.venv/bin/ruff check .                  # All checks passed!
.venv/bin/mypy src                      # Success: no issues found in 10 source files
.venv/bin/python scripts/demo_trace.py  # TERMINATE at step 17; escalations auto-approved
.venv/bin/python scripts/demo_trace.py --deny-escalations  # session ends at step 7
.venv/bin/python experiments/run_all.py # regenerates results/ (gitignored)
```

## What exists

Compared with the proposal timeline: weeks 1–2 (rule format), 3–5 (runtime),
6–8 (harness and scenarios) and a first pass of 9–11 (experiments) are done.

| Proposal component | Where | Status |
|---|---|---|
| Rule spec in AGT YAML conventions, same file as per-call rules | `src/seqmon/spec.py`, `docs/rule_format.md`, `policies/examples/` | Done (`sequence_rules:`). Standalone layout still supported. |
| Cumulative aggregate over a rolling window | `CumulativeConstraint` (sum / count / distinct; `attribute:` for named quantities) | Done |
| Rate limits, per tool or total | `RateConstraint` (`actions` empty = total) | Done |
| Ordering: B must never follow C | `OrderingConstraint` (`before` → `after` within window) | Done |
| Ordering: B must be preceded by A | `OrderingConstraint(mode="require")`, `policies/examples/required_approval.yaml` | Done 2026-10-27 (O(1) state). Not yet used by any bench scenario. |
| Scope drift vs declared scope | `ScopeConstraint` | Done (built ahead of plan, 2026-09-15) |
| Session state, bounded memory | `src/seqmon/state.py` (per-rule deques, running sums, configurable cap, idle-session expiry) | Done. Bounded per session by rules x `max_events_per_window`; a session returning after the longest window starts fresh; violation history capped at 1,000. Abandoned sessions are swept only with a `clock` or `shared_time_base=True` (R2-M1); by default they are kept. Also unbounded: `FakeAGTInterceptor.terminated` (one id per terminated session). |
| Incremental evaluator | `IncrementalEvaluator.on_action` (alias `SequenceEvaluator.observe`) | Done, O(rules) per event. Late timestamps clamped; future ones bounded only with a `clock`. |
| Responses log / escalate / terminate | `Response` (aliases of warn / pause / break), `Decision`, `EscalationHook` / `TerminationHook`, `SequenceMonitor.approve` | Done. Default hooks are no-ops. The runtime must hold the session on ESCALATE; approval re-arms the rule. |
| AGT adapter | `src/seqmon/adapters/` (`PerCallEngine`, `CallFeed`, `FakeAGTInterceptor`, `AGTPerCallEngine`) | Real AGT `PolicyEvaluator` wrapped as a `PerCallEngine` (2026-10-27, optional, lazy). **No hook into AGT's live interceptor chain.** |
| Harness and scenarios | `bench/` (30 seeded scenarios), `bench/score.py`, `bench/naive.py` oracle | Done (scripted traces only) |
| Experiments | `experiments/` (detection, damage before detection, threshold sweep, overhead) | Done for scripted traces |

Results on scripted traces against `policies/example.yaml`, reproduced on
2026-10-06 after the review fixes (byte-identical to the outputs before
them): adversarial 11/11 detected, evasion 2/10, benign false positives 0/9.
Overhead is about 3.4-3.5 µs/event, flat from 5,000 to 100,000 events. The
naive rescan takes about 10,000 µs/event at 100,000 events. This is a
microbenchmark on one machine.

## What is incomplete

1. **No real AGT integration.** The per-call engine is simulated: hard-coded
   `allow` in `bench/`, and `FakePerCallEngine` in the demo. The latter matched
   AGT's real `PolicyEvaluator` on 36 calls (`scripts/check_agt_compat.py`).
   The real hook is blocked on open questions 3–5 (schema rejection, where
   session id and timestamp come from, result sizes only known after
   execution).
2. **The "must be preceded by" ordering form** is missing.
3. **No LLM-driven agent.** All traces are hand-built and seeded. End-to-end
   overhead and non-scripted behaviour are unmeasured.
4. **AGT version drift.** The YAML format targeted here was removed from AGT
   `main` on 2026-07-29 (ACS v5). It is still present at `v5.0.0`. A target
   version needs to be chosen (open question 2).
5. **Comparison with AGT's own stateful pieces** (`MCPSlidingRateLimiter`,
   `BudgetTracker`, Context Accumulation Governance on `main`) has not been
   written.
6. **No commits were made on 2026-10-06.** All of today's changes,
   including both fix rounds, are uncommitted in the working tree on
   `progress-report`. Commits were not requested by the user. A suggested
   split is in `WORKLOG.md` (fix round 1, M5, plus one commit for round 2).
   The report's Code line says the work is uncommitted (R2-M2). If the
   user commits and pushes, replace that line with the commit hash.
7. **REVIEW.md status.** Round 1: B1 and M1-M4 are fixed. M5 (commits) is
   declined until the user asks. Round 2: R2-M1 is fixed (the idle sweep
   no longer reads other sessions' timestamps). R2-M2 is handled by
   rewording the report. R2-m1 to R2-m4 are fixed. Still open: MINOR 4, 10,
   part of 11 and part of 14 (see `WORKLOG.md`).

## Known weaknesses

- **8 of 10 evasion scenarios beat the monitor.** These are: staying just
  under a threshold, hopping between windows, splitting across sessions
  (state is per session), sending just outside the ordering window, pulsing
  under a rate limit, drifting slower than the scope window, and staying
  under the daily budget. All are inherent to fixed-threshold, fixed-window,
  per-session rules.
- **The memory backstop can be flushed.** About 1,000 zero-row calls push
  damaging events out of the per-window cap (`backstop-flush`). Making the
  cap configurable (this checkpoint) does not fix it.
- **Detection is never before the tripping call.** The monitor sees calls
  the per-call engine already allowed, so the call that crosses a threshold
  runs. For ordering rules that call *is* the harm (the external send).
- **Rule shadowing.** Under `policies/example.yaml`, `distinct-table-sprawl`
  never fires first, because `resource-scope-drift` always pre-empts it.
- **Thresholds trade off false positives.** Lowering `bulk-customer-read` to
  4,000 catches every row-exfiltration scenario in the suite but flags
  `high-volume-analytics` (1/9 false positives).
- **AGT's JSON schema rejects combined files** (`additionalProperties:
  false`). The pydantic loader accepts them.
- **Overhead is about 3.0-3.6 µs/event** across the 2026-10-06 runs and
  session sizes. These are uncontrolled, noisy measurements; see `WORKLOG.md`.
- **Timestamps must be trusted** unless a `clock` is passed. Without one, a
  single far-future timestamp still empties that session's windows. Use one
  time base per monitor. Since R2-M1 it no longer affects other sessions
  unless `shared_time_base=True` is set.
- **No cross-session expiry by default.** Without a `clock` or
  `shared_time_base=True`, sessions that never return are kept. No shipped
  entry point (demo, `bench/`) sets either.
- **The work is uncommitted.** `HEAD` and `origin/progress-report` are
  `ec4b486`. The report says so in its Code line. Committing and pushing
  before submission is the user's decision (REVIEW.md M5, R2-M2).
- **ESCALATE does not pause anything by itself.** The demo auto-approves
  every escalation and says so.
- **Editable install on macOS.** The `.venv` `.pth` file is marked `hidden`,
  so a bare `import seqmon` fails outside pytest and the scripts. See the
  README note.
