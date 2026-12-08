# Progress Report 4 (October 27, 2026): video narration script

Target length is about 4.5 minutes, roughly 650 words at 150 words a minute.
The visuals are the report's own figures, the editor and the terminal, so no
separate slide deck is needed. Show the figure named in each scene full screen.

**Before recording:** open a terminal in the repository root and run the
baseline once so it starts quickly on camera. It needs pydantic, which `.venv`
lacks:
`/opt/anaconda3/bin/python experiments/agt_baseline.py`
Open these in the editor: `src/seqmon/adapters/agt_real.py` (`AGTPerCallEngine.check`),
`bench/baseline.py` (module docstring), `policies/examples/required_approval.yaml`,
and `src/seqmon/evaluator.py` (the `if rule.mode == ORDER_REQUIRE:` branch of
`_check_ordering`).

---

## Scene 1: Title (0:00–0:10)

*Show: the report's title page.*

Hi, I'm Prashan Sapkota. This is Progress Report 4 for my project on detecting
cumulative policy violations in AI agents. It covers the three weeks since
Report 3 on October 6.

## Scene 2: What changed, and the scorecard (0:10–0:45)

*Show: the plan-vs-status table in section 2 of the report.*

The biggest change answers your main feedback on the earlier reports: the
per-call comparison isn't simulated anymore. Microsoft's real Agent Governance
Toolkit evaluator, version 3.5.0, now runs on the same 30 trajectories as
seqmon, and I measure the damage done before anyone steps in.

Here's how that compares with Report 3's plan. Done: the real baseline, the
missing ordering rule, and two bug fixes. Not done: the live AGT hook, which is
still blocked on open questions, plus the LLM agent, the bigger benign suite,
and the backstop-flush policy.

## Scene 3: Code: calling AGT's real evaluator (0:45–1:20)

*Show: `src/seqmon/adapters/agt_real.py`, `from_policy_file` and `check`.*

This is the adapter. `from_policy_file` loads my policy with AGT's own YAML
loader. AGT reads its `rules` section and ignores my `sequence_rules`, so one
file drives both layers. `check` passes each call to AGT's `PolicyEvaluator`
and wraps AGT's decision in seqmon's per-call verdict. AGT is loaded lazily, so
seqmon itself still depends only on PyYAML. There's also a compatibility check:
my earlier stand-in engine and the real one agree on all 36 calls.

## Scene 4: Code: how damage is measured (1:20–1:55)

*Show: the docstring at the top of `bench/baseline.py`.*

The proposal feedback said damage-before-detection wasn't defined, so here's
the definition, in code. An intervention is the first call that AGT refuses or
that seqmon flags as escalate or terminate. Detection delay is how many calls
pass between the first harmful call and that intervention. Exposure is the
records and dollars from calls that actually ran, up to and including the
intervention. I also record whether the harmful call itself, like the external
send, still went through. Each scenario runs three times on the identical
trace: AGT alone, AGT plus seqmon with escalations approved, and with them
denied.

## Scene 5: Demo: the real baseline run (1:55–2:50)

*Switch to the terminal and run `/opt/anaconda3/bin/python experiments/agt_baseline.py`.
Scroll to the per-suite summary (Figure 3), then show Figures 1 and 2.*

Here's the run. On the 11 attacks, AGT alone stepped in on only 2, both through
its secret-table rule, and 10 harmful calls ran. With seqmon, it stepped in on
all 11. The records read before intervention dropped from 32,761 to 8,406, and
the dollars spent from $200.40 to $50.90. When escalations are denied, only 2
harmful calls run.

The median detection delay is 6 calls. Budget-drain pulls the mean up to about
18, because it takes 100 small charges to cross the $50 limit. On the 9 benign
traces, seqmon raised no alerts. The 3 benign interventions are all AGT's
1,000-row cap, and they're the same in every condition.

## Scene 6: Code: "B must be preceded by A" (2:50–3:25)

*Show: `policies/examples/required_approval.yaml`, then the require branch in
`src/seqmon/evaluator.py`.*

The second addition is the ordering form from the proposal that was still
missing. This rule says a refund must have a manager approval in the same
session within the last hour, and no single call can show that. In the
evaluator, an approval just stores a timestamp. A refund with no stored
timestamp, or one that's too old, fires the rule, and here the response is
terminate. So the state is one timestamp per rule per session, not a queue of
events. A property test checks it against the naive reference evaluator.

## Scene 7: Bug fixes and testing (3:25–3:50)

*Show: Figure 4, the test run.*

I also fixed BUG-006, the worst open bug. A rule that needed more events than
the memory cap could never fire, and nothing said so. Now the monitor refuses
that policy when it's built. BUG-008, a NaN timeout that was accepted, is fixed
too. A separate test pass re-ran every claim, checked four scenarios by hand,
and added 56 adversarial tests: 497 now pass. The six earlier result files
came out byte-for-byte identical.

## Scene 8: Challenges and next steps (3:50–4:30)

*Show: section 4, then section 5.*

There are honest limits. seqmon only sees a call after AGT allows it, so the
call that crosses a threshold still runs. In read-then-send, that call is the
send itself. AGT alone catching 2 attacks depends on the policy I wrote for
it. And 8 of 10 evasions still get through. The float bug, where 500
ten-cent charges add up to just over $50, is still open, and the test pass
found one new bug.

Next: exact money accounting, a much larger benign suite with a measured
false-positive rate, the live AGT hook compared against AGT's own stateful
limiters, an LLM-driven agent, and the backstop flush. Thank you.

---

## Sources for the numbers

| Claim | Source |
|---|---|
| Real AGT v3.5.0 PolicyEvaluator, 30 scenarios, 3 conditions | `experiments/agt_baseline.py`; `results/agt_baseline.csv` |
| 36/36 calls agree | `scripts/check_agt_compat.py`; report Figure 5 |
| Adversarial 2/11 vs 11/11; 10/11, 6/11, 2/11 harm ran | `docs/evidence/agt_baseline_output.txt`, per-suite summary |
| 32,761 → 8,406 records; $200.40 → $50.90 | same file, "records before" / "$ before" |
| Median delay 6, mean 18.3; budget-drain 100 | `results/agt_baseline.csv`, `detection_delay_steps` |
| Benign 3/9 all per-call cap, 57 refused; no seqmon alert | `agt_baseline_output.txt` footer |
| Evasions 2/10 | per-suite summary, evasion rows |
| Metric definitions | `bench/baseline.py` docstring |
| require mode, one timestamp per rule/session | `src/seqmon/evaluator.py` `_check_ordering`; `policies/examples/required_approval.yaml` |
| BUG-006, BUG-008 fixed; BUG-001/002, BUG-010 open | `BUGS.md`; report §2.3 and §4 |
| 497 passed, 7 skipped, 13 xfailed; 56 adversarial tests | `docs/evidence/screens/tests.txt`; report §2.3 |
