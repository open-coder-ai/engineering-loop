---
name: build
description: Stage 3 of the engineering loop. Build the tasks in plan.md on the feature branch, tests first, with separate agents writing tests, writing code and reviewing, and every test really run. Use on its own to build or resume a planned spec.
argument-hint: "[spec number]"
---

# Engineering loop: build

Load `engineering-loop:rules` first, and `models.md`, `check-packs.md`, `run-log.md` and `findings-format.md` beside it. You are the
orchestrator agent. Here you never write or fix code or tests: you start agents, run things, check, route and commit.
The plan decides and build implements it (rules: The plan decides); what the plan lacks is a PLAN GAP.

## For each task whose "After" tasks are done
`begin` before every agent and `end` after each return and your own check of it, as the rules say (Run log;
`--stage build --task T[nn]`; the small path's builder and reviewer agents included).
1. **Check the task against the plan.** Read the task with `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py"
   [spec-folder] --task T[nn]`: it prints the task, its approach sections and its coverage rows, and no more of the
   plan. Hand each agent the plan path and the task ID with that command, never the plan's text; it reads only the
   files the task names, the tests and the pack files. Where they differ, the plan's approach and coverage rows win;
   correct the hand-off and note it.
2. **The path and the packs are the plan's**: its `→ small` or `→ full`, and the packs that command printed. You derive
   neither. Each agent is handed only the section it applies, printed by `python
   "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan [spec-folder]/plan.md --task T[nn] --section [Tests, Code
   or Review]` (Tests for the test author and the builder's tests, Code for the implementer and the builder's code).
3. **Tests first.**
   - Full: start `engineering-loop:test-author-agent`.
   - Small: start `engineering-loop:builder-agent` and ask for tests only.
   Run the new tests yourself. They must fail because the behaviour is missing, not because of setup errors.
   Then lock them, and note the commit the task started from. The lock is the kept file
   `[spec-folder]/tests-lock.json`; it lasts to the merge, and the gate and the verification record both read it.
   - Small: run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit`, commit the tests,
     "[nnn] T[nn] tests: title", then lock that commit's files:
     `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" lock [spec-folder] --task T[nn] --commit
     [tests commit]`.
   - Full: the tests stay uncommitted, so record them and lock the record:
     `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" record --manifest
     [spec-folder]/.run/handoff/T[nn]/handover.json`, then
     `... check_tests_locked.py" lock [spec-folder] --task T[nn] --manifest
     [spec-folder]/.run/handoff/T[nn]/handover.json`.
   - On both paths add `--also [file]` for each fixture the tests read and for the test runner's configuration, so
     a later change to what decides the outcome is caught too.
   - Commit the specs repo: the lock file is part of the record.
   - **A test that must be corrected later** (the reviewer agent or a test author agent says it is wrong) is never
     changed by a commit subject, and the lock file is never removed, emptied or edited by hand: the gate refuses a
     locked path whose hash differs from the last committed lock unless the lock's change list records a reason and an
     approver for that path, and refuses a removed file, task or path. The test author agent corrects it; record the
     corrected files (`... check_tests_locked.py" record --manifest [spec-folder]/.run/handoff/T[nn]/correction.json`),
     then `... check_tests_locked.py" lock [spec-folder] --task T[nn] --manifest
     [spec-folder]/.run/handoff/T[nn]/correction.json --reason [why] --approved-by [the agent that found it wrong]`.
     The approver is the test author agent or the reviewer agent (compared without plugin prefix, case or separators),
     never the implementer, builder or orchestrator agent. A wrong entry (build output such as `.pyc`; nothing else) is
     removed only with `... check_tests_locked.py" lock [spec-folder] --task T[nn] --drop [path] --reason [why]
     --approved-by [agent]`, and recorded; a real file is never dropped, and one locked by mistake needs a person. A
     changed lock makes any verification record stale, and a changed locked test always needs a person at merge (the
     rules, rule 1).
4. **Code.**
   - Full: start a fresh `engineering-loop:implementer-agent`, and give it the full path of `evidence.md`.
   - Small: continue the same builder agent; it may not touch the committed tests.
5. **Check it yourself.** Run the task's tests, then the whole suite (unit, integration, and end-to-end where the
   task touches them), lint and type checks; read the real output. Then run the three scripts in one call and read
   its three lines:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_task.py" [spec-folder] --task T[nn] --base [commit the task
   started from]`. It runs `check_tests_locked.py verify-lock`, `check_sizing.py` and `select_checks.py diff` and
   prints one line each, the full text only for one that fails.
   - verify-lock: a locked file that changed (a test, a fixture, the runner's configuration) is a wrong report: it
     goes back to the same agent to restore, as a fix round.
   - sizing: "EXCEEDED" is a PLAN GAP (below), and so is a public interface changed inside an ordinary source file,
     which it cannot see. Where the line says more lines are held back, read
     them with `check_sizing.py [spec-folder]/plan.md T[nn] --base [commit the task started from]`.
   - select_checks: "UNDECLARED by the plan" is a PLAN GAP.

   Then confirm that every new dependency in the diff is one the plan names and that it resolves and installs; one the
   plan does not name is a PLAN GAP.
6. **Review.** Run `begin` for each reviewer with `--findings-file` naming the one file it may save (below), then start
   `engineering-loop:reviewer-agent` with the diff, the task, its approach sections and coverage rows,
   the Review section of the task's packs except the security pack's (the security reviewer applies that), the path
   of `findings-format.md`, the real output line of your run of the task's tests in
   step 5, and one line: "tests and code by: one agent / separate agents".
   When the diff selection said "security reviewer agent: yes", start `engineering-loop:security-reviewer-agent` at
   the same time, in its own session, with only the diff, the spec's requirements and constraints, the Code and Review sections
   of the security pack and of the dependencies pack when a dependency changed (`... select_checks.py" diff ...
   --section Code --section Review --only security,dependencies`), and the path of `findings-format.md` →
   `[spec-folder]/.run/handoff/T[nn]/findings-security.md`. Give
   neither reviewer the other's findings. Both have Bash and write their own findings file, so you never retype a
   reply: give each the exact file and command, `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py"
   save-findings [spec-folder] [spec-folder]/.run/handoff/T[nn]/findings-review.md` (`findings-security.md` for the
   security reviewer; `-round2`, `-round3` for a later round, an earlier round's file is never overwritten; name it at
   that round's `begin`), and tell it to give the findings on stdin and reply with only the line that prints. The
   script refuses any other file, checks every line and the count, writes nothing on a refusal (the agent runs it
   again) and records nothing: the return is yours, below. When each returns, run `... collect_run_summary.py" end
   [spec-folder] --stage build --agent [name] --task T[nn] --model [model, or inherit] --findings-file [that file]`
   (add `--tokens`): it checks the count again and prints whether to read the file. Read it only when blocking is more
   than 0, and confirm each finding's file and line exist. It proves the count, not the wording.
7. **Fix rounds**, at most three, by the same implementer or builder agent (the rules, Fix round), from the findings
   files or the real output of a failed check. A security finding is routed exactly like the reviewer's; you never
   waive one. Re-run only the check that failed, then verify-lock (`check_task.py`); each reviewer re-reviews only
   what changed, from its own earlier findings. A finding that asks for something the plan lacks is a PLAN GAP, not a
   fix round.
8. Run `git status` in the production repo and look for untracked loop files (`.run/`, notes, specs): move them to
   the spec folder first. Then run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit` and read
   its output; a refusal goes to the same agent as a fix round. **Commit** "[nnn] T[nn]: title", record the task in
   the run log (`collect_run_summary.py record ... task`, with the declared and actual file counts `check_sizing.py`
   printed) beside the agents, findings, wrong reports caught and rounds already recorded, then run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage build`.

## When a guardrail refuses
A refusal from the loop's own gate ("tests locked:", "loop files:", "spec first:"), from a check script (REFUSED) or
a Chock refusal at a tool call or at commit: read "A refusal" in `guardrails.md` and `gate-layers.md`. Its text goes
to the same agent as a fix round; one that needs a person parks the task (`item.json`: "Stages in item mode" in `project-mode.md`). Never commit with hooks skipped. Every one is recorded with
`collect_run_summary.py record [spec-folder] refusal --policy [name] --agent [name] --where [place]` (and `--rounds`).

## When a task keeps failing
Write a short diagnosis in `[spec-folder]/.run/handoff/T[nn]/diagnosis.md`, then route once:
| Diagnosis | Action |
| --- | --- |
| The test is wrong | Back to a test author agent with the diagnosis |
| A coverage row is wrong, the approach is a dead end, or the plan is silent or wrong | A PLAN GAP: build tries no second approach |
| Still failing | Mark failed; dependents are blocked; independent tasks carry on |

## A PLAN GAP
An agent returns "PLAN GAP" or "TEST QUESTION", or your check finds EXCEEDED, UNDECLARED or an unlisted dependency: stop that task and
write the one question to `[spec-folder]/.run/handoff/T[nn]/gap.md`. Run the plan stage's fix round on that task (plan,
step 6), read the amended task again (step 1) and resume; independent tasks carry on. You never edit plan.md. A gap whose answer is already in the plan is a fix round for the task, not a gap. Record
every PLAN GAP in the run log ("Run log" in the rules core); the third on one task fails it.

## After the last task
- If there are two or more tasks, start `engineering-loop:reviewer-agent` once on the whole branch diff against the whole
  plan ("branch review"): pieces that pass alone but conflict together, anything built that the plan does not contain.
  Pick the packs for the whole branch first (`... select_checks.py" diff --base [where the branch left the default
  branch] --section Review`) and give it that output; when that selection says "security reviewer agent: yes", start
  `engineering-loop:security-reviewer-agent` on the whole branch diff at the same time.
  Each saves its own findings to `[spec-folder]/.run/handoff/branch/findings-review.md` (the security reviewer's
  alongside it), through `save-findings` and `end --findings-file`, as above.
- The full suite runs at the start of verify. Continue to verify. If any task is failed, stop and report.
