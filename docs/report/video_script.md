# Progress Report 3: video narration script

Target length is about 4 minutes, roughly 585 words at 150 words a minute.
Slides: https://claude.ai/artifact/HW1E3bZ8ATW3vthwao66g8 (9 slides). The same
text is in each slide's speaker notes.

**Before recording:** open a terminal in the repository root. Run the demo once
so it starts quickly on camera:
`.venv/bin/python scripts/demo_trace.py`

---

## Slide 1: Title (0:00–0:10)

Hi, I'm Prashan Sapkota. This is Progress Report 3 for my project seqmon. I'll
focus on what's new since Report 2, then sum up the work to date.

## Slide 2: From prototype to an AGT-shaped system (0:10–0:40)

Quick reminder: seqmon catches harm spread across many tool calls that the
stateless per-call engine allows one by one. Report 2 had a working prototype,
but the per-call side was a hard-coded "allow", rules lived in their own file,
and responses were just flags. Since then the code went from 939 to 2,133 lines
and the tests from 110 to 426. And after every fix below, the detection results
are byte-for-byte identical.

## Slide 3: Report 2's plan and feedback: status (0:40–1:05)

Here's an honest scorecard against Report 2's plan and your feedback. I read
AGT's real source and built an adapter that matches its evaluator, but the live
hook is still blocked. This video explains the code and shows pause and
terminate. Simulated results are labelled. Damage-before-detection is measured
on one shared trace. Cross-session rules, daily limits and the LLM agent haven't
started; the review and testing took priority.

## Slide 4: One policy file drives both layers (1:05–1:30)

First change. I cloned AGT and read its evaluator: rules are sorted by priority,
the first match decides, and nothing is remembered. So I put sequence rules in
the same file as AGT's own rules. AGT's loader accepts this file and ignores my
section; seqmon ignores theirs. The per-call rule caps a single query at 1,000
rows; the sequence rule caps the hourly total at 5,000.

## Slide 5: How a rule pauses or terminates a session (1:30–2:05)

*Optional: show `src/seqmon/adapters/fake_agt.py`, `FakeAGTInterceptor.submit`,
in the editor.*

Second change, and this is the code that answers how the system pauses or
terminates. Every call goes through submit. If the session was already
terminated, it's refused. Then the per-call engine decides, and only an allowed
call reaches the monitor's on_action. If the decision is terminate, I remember
the session id and refuse everything after. If it's escalate, that's the pause:
an approver is asked. Saying no ends the session. Saying yes re-arms the rule,
so the next breach asks again. Before this, one approval silenced the rule for
the rest of the session.

## Slide 6: Demo: the Report 2 trace, now through both layers (2:05–2:50)

*Switch to the terminal and run `.venv/bin/python scripts/demo_trace.py`.*

This is the same 32-call trace as Report 2, but now every call goes through the
interceptor you just saw. The per-call column is a real rule evaluation: any
query over 1,000 rows is denied, and the agent reads 400 at a time, so all calls
pass. At step 7 the scope rule ESCALATES; with no human configured it's
auto-approved, and the demo says so. At step 17 the cumulative rule TERMINATES
and the last 15 calls, including the external send, are refused.

*Run `.venv/bin/python scripts/demo_trace.py --deny-escalations`.*

Now with deny-escalations: the session stops at step 7. Same trace, three
outcomes: 10,860 rows, 5,260, or 1,260. The per-call side is my
re-implementation, labelled as simulated.

*Switch back to the slides.*

## Slide 7: A design review found five runtime flaws (2:50–3:15)

Fourth, I reviewed my own runtime and found real flaws. One event with a
far-future timestamp emptied every window. Memory was bounded per session but
not per process. One approval muted a rule forever. And reusing AGT's action key
created a filter that matched nothing. A second round found sessions affecting
each other. All are fixed with tests, and the results didn't move.

## Slide 8: 110 → 426 tests, and 9 bugs written down (3:15–3:40)

Fifth, an adversarial test pass: boundary, property and state-bound tests, 426
in total, 96% coverage, strict mypy clean. It exposed nine bugs, each pinned by
a strict expected-failure test. The worst, BUG-006: a rule that needs more
events than the memory cap can never fire. That's the real limit of window
retention. Another: five hundred ten-cent charges sum to slightly over fifty
dollars.

## Slide 9: Work to date, and what comes next (3:40–4:05)

To sum up the project to date: a monitor with four rule types at constant cost
per event, 30 labelled scenarios and four experiments, and now one policy file
shared with AGT, an interceptor that really pauses and terminates, and a
reviewed, heavily tested runtime. Next: run AGT's real evaluator alone and with
seqmon on identical trajectories and measure the damage, then fix the open bugs.
Thank you.

---

## Sources for the numbers

| Claim | Source |
|---|---|
| 939 → 2,133 lines; 110 → 426 tests | Progress Report 2 §2.1 and §3; `docs/report/CLAIMS.md` |
| Results byte-identical after fixes | `WORKLOG.md` fix round 1 "Effect on results", fix round 2 "Verification" |
| 36/36 calls agree with AGT, only 4 match a rule | `WORKLOG.md` 2026-10-06 §4; `scripts/check_agt_compat.py` |
| Demo: steps 7 and 17; 10,860 / 5,260 / 1,260 rows | `docs/evidence/demo_output.txt`; `scripts/demo_trace.py --deny-escalations` |
| Review flaws and fixes | `REVIEW.md`; `WORKLOG.md` M1–M4, R2-M1; `BUGS.md` BUG-009 |
| 412 passed, 14 xfailed, 96% coverage; 9 bugs | `docs/evidence/test_run.txt`, `coverage.txt`; `BUGS.md` |
| 500 × $0.10 = 50.00000000000044 | `BUGS.md` BUG-001 |
