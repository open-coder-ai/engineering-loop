# Build step 7: fix rounds, a task that keeps failing, a spec gap

7. **Fix rounds**, at most three, by the same implementer or builder agent (the rules, Fix round) for the first two
   and a fresh one for the third, from the findings files or the failing output (evidence.md: save it and give the path of
   the full log, not its lines). Before each round after a failed check, pipe that output to `python
   "[plugin scripts path]/collect_run_summary.py" fingerprint [spec-folder] --task T[nn]` (the run log,
   "Repeated failure"): exit 1 means the same failure as the last round, so start no further round and go to "When a
   task keeps failing". Also compare `git status --short` (it lists untracked files) and `git diff --stat` (tracked changes) taken before and
   after the round that just returned: both identical means it changed nothing, which counts as the same failure, so start no further round and go to "When a task keeps failing" the same way. Each round's agent is given the task's `Ruled out:` lines (`run-log.md`). The third round's agent is a new `engineering-loop:implementer-agent` (small path: a new
   `engineering-loop:builder-agent`), given the diagnosis written for the table below, every open findings file,
   and the task as in step 1, never the earlier agent's conversation. It may not touch the locked tests.
   A round for a `[behaviour]` finding (`findings-format.md`) begins with its test: the test author agent (small path:
   the builder agent, tests only) writes one new test from the input the finding names; you run it on the unfixed code and record its red run
   (`record ... red`), then lock and commit it: in a new file as step 3 does, in a locked file as a correction (`references/tests-first.md`, the last point). Only then does the implementer or builder agent fix. Before you record
   the task, check that each `[behaviour]` finding has a red record after its return (`run-log-build.md`, Behaviour
   findings); nothing prints them for you. Re-run the check that failed, then verify-lock (`check_task.py`); after any fix round that changed code, re-run step 5's
   whole-suite run before the commit, which happens only on green (the lines of `baseline.md` aside); each reviewer re-reviews only
   what changed, from its own earlier findings. A re-review of a bypass finding runs variants of the original
   reproduction at the fix commit, not only the one, and gives "forms tried / forms held" or "unmeasured" in a `counted:` line (`findings-format.md`); it applies
   to bypass findings only. A fix round's return with no `Cause:` line, or whose `Evidence:` line is not in the output it cites, goes back to the same agent as a fix round (`end --wrong-report`, the rules, Never
   accept a report); it does not count toward the two wrong reports that send a task's path to the planner as a PLAN GAP (the rules, Sizing). A `Cause:` line is text
   you read; it proves nothing by itself. A finding that asks for something the plan lacks is a PLAN GAP, not a
   fix round. A finding that a requirement cannot be met as written (`findings-format.md`) is neither: it is a SPEC GAP
   (below); never send it to the implementer.

## When a task keeps failing
Write the diagnosis in `[spec-folder]/.run/handoff/T[nn]/diagnosis.md` in the shape of `templates/diagnosis.md`, then route once:
| Diagnosis | Action |
| --- | --- |
| The test is wrong | Back to a test author agent with the diagnosis |
| A coverage row is wrong, the approach is a dead end, or the plan is silent or wrong | A PLAN GAP: build tries no second approach; record the dead end (`run-log.md`, Ruled out) |
| Still failing | Mark failed; dependents are blocked; independent tasks carry on |

## A SPEC GAP
A finding that a requirement cannot be met as written (`findings-format.md`): stop that task and write the finding to its
`gap.md`. In an item run (`project-mode.md`) do not re-spec: end the item `parked`. Otherwise record `collect_run_summary.py record [spec-folder] spec-gap --task T[nn] --why [the finding]`
(a second one in the run exits 1: the task fails, the finding is the reason), run spec step 6 once for that requirement
(rewrite it, critic re-run), then the plan stage's fix round on the task and resume. Never rewrite a requirement yourself
outside spec step 6, and never build against it as written.
