---
name: build
description: Stage 3 of the engineering loop. Build the tasks in plan.md on the feature branch, tests first, with separate agents writing tests, writing code and reviewing, and every test really run. Use on its own to build or resume a planned spec.
argument-hint: "[spec number]"
---

# Engineering loop: build

**Inner loop of this stage.** You, the orchestrator agent, run it. Its agents are in `agents/` beside this file: test author agent, implementer agent, builder agent, reviewer agent, security reviewer agent.

Load `engineering-loop:rules` first. You are the orchestrator agent. Here you never write or fix code or tests: you start
agents, run things, check, route and commit.

## For each task whose "After" tasks are done
Before starting any agent, check the budget and then record its start, as the rules say:
`python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" budget [spec-folder]`; on exit 1 start nothing and
record no `start`. Otherwise `... collect_run_summary.py" record [spec-folder] start --stage build --agent
[name] --task T[nn] --model [model, or inherit]`.
After each return and your own check of it, record `... collect_run_summary.py" record [spec-folder] agent --stage
build --agent [name] --task T[nn] --model [model, or inherit]` (and `--tokens`). The small path records the builder
agent and the reviewer agent the same way; the run summary is refused for a committed task with none. A fix round or a resumed agent is another start before and another `agent` after.
Give every agent the full spec folder path: it writes its notes and hand-overs there, never into the production repo.
Documentation, README and changelog changes are tasks like any other: they are built here, never added in ship.
1. **Check the task against the plan.** Read the task, its approach sections and coverage rows. Where they differ,
   the plan's approach and coverage rows win; correct the hand-off and note it. If spec.md changed after the spec
   stage, the spec critic agent re-reads the changed requirements first and `check_coverage.py` re-checks the plan.
2. **Choose the path** from the sizing block and the task's risk (rules: small or full). **Pick the check packs:**
   `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan [spec-folder]/plan.md --task T[nn]`. Every
   agent you start for this task gets the pack files it printed, by full path.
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
     changed by a commit subject, and the lock file is never removed, emptied or edited by hand: the gate compares
     each locked path's hash with the last committed version of the lock, and refuses a differing hash unless the
     lock's change list records a reason and an approver for that path; a removed file, task or path is refused too. The test author agent corrects it; record the corrected files
     (`... check_tests_locked.py" record --manifest [spec-folder]/.run/handoff/T[nn]/correction.json`), then
     `... check_tests_locked.py" lock [spec-folder] --task T[nn] --manifest
     [spec-folder]/.run/handoff/T[nn]/correction.json --reason [why] --approved-by [the agent that found it wrong]`.
     A wrong entry (build output such as `.pyc`; nothing else) is removed only with
     `... check_tests_locked.py" lock [spec-folder] --task T[nn] --drop [path] --reason [why] --approved-by [agent]`;
     the drop is recorded; a real file is never dropped, and one locked by mistake needs a person.
     The approver is the test author agent or the reviewer agent, never the agent that wrote the code. The approver's name is compared without its plugin prefix, case or separators; the implementer, builder and orchestrator agents are refused. A changed
     lock makes any verification record stale.
     The local merge check accepts a locked test changed with a recorded reason and approver;
     `verify_record.py ci --merge` refuses any such change, because CI cannot trust an approval written locally. A
     changed locked test therefore always needs a person at merge.
4. **Code.**
   - Full: start a fresh `engineering-loop:implementer-agent`.
   - Small: continue the same builder agent; it may not touch the committed tests.
5. **Check it yourself.** Run the task's tests, then the whole suite (unit, integration, and end-to-end where the
   task touches them), lint and type checks; read the real output. Then run the three scripts and read their output:
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" verify-lock [spec-folder]`. A locked file
     that changed (a test, a fixture, the runner's configuration) is a wrong report: it goes back to the same agent
     to restore, as a fix round.
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_sizing.py" [spec-folder]/plan.md T[nn] --base [commit the task
     started from]`. "EXCEEDED" means escalate small → full. It sees only what paths show; a changed public
     interface inside an ordinary source file is yours to find.
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base [commit the task started from] --plan
     [spec-folder]/plan.md --task T[nn]`. It prints the areas the diff really touches. Exit 1 ("UNDECLARED by the
     plan") is a finding: handle it as the rules say, and use the packs it printed, not the plan's, from here on.

   Then confirm by reading the diff that test files are unchanged since they were handed over and that the diff
   stays inside the task and its sizing block; escalate if it does not. Confirm new dependencies resolve and install.
6. **Review.** Start `engineering-loop:reviewer-agent` with the diff, the task, its approach sections and coverage rows,
   the pack files for the areas the diff touches, and one line: "tests and code by: one agent / separate agents".
   When the diff selection said "security reviewer agent: yes", start `engineering-loop:security-reviewer-agent` at
   the same time, in its own session, with only the diff, the spec's requirements and constraints, the security
   pack, and the dependencies pack when a dependency changed → `[spec-folder]/.run/handoff/T[nn]/findings-security.md`. Give
   neither reviewer the other's findings. Neither agent can write files: save each reply, unchanged and in full, to
   `[spec-folder]/.run/handoff/T[nn]/findings-review.md` and `findings-security.md` before acting on it, each written from the
   reply as a whole with one write; never retype, rewrite, shorten or reorder it, and never overwrite an earlier
   round's file (`findings-review-round2.md`, `-round3`). Then run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" findings
   [spec-folder]/.run/handoff/T[nn]/findings-review.md` (and the same for `findings-security.md`); a refusal means
   save the reply again from the agent's reply, in full. It proves the count,
   not the wording. Confirm each finding's file and line exist, in both files.
7. **Fix rounds**, at most three, by the same implementer or builder agent, from the findings files or the real
   output of a failed check. A security finding is routed exactly like the reviewer's; you never waive one. Re-run
   step 5; each reviewer re-reviews only what changed, from its own earlier findings.
8. Run `git status` in the production repo and look for untracked loop files (`.run/`, notes, specs): move them to
   the spec folder first. Then run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit` and read
   its output; a refusal goes to the same agent as a fix round. **Commit** "[nnn] T[nn]: title", update
   progress.md, and record the task in the run log (`collect_run_summary.py record ... task`, with the declared and
   actual file counts `check_sizing.py` printed) beside the agents, findings, wrong reports caught and rounds
   already recorded.

## When a guardrail refuses
A refusal from the loop's own gate ("tests locked:", "loop files:", "spec first:"), from a check script (REFUSED) or
a Chock refusal at a tool call or at commit is handled as the rules say: its text goes to the same agent as a fix
round; one that needs a person parks the task. Never commit with hooks skipped. Every one is recorded with
`collect_run_summary.py record [spec-folder] refusal --policy [name] --agent [name] --where [place]` (and `--rounds`).

## When a task keeps failing
Write a short diagnosis in `[spec-folder]/.run/handoff/T[nn]/diagnosis.md`, then route once:
| Diagnosis | Action |
| --- | --- |
| The test is wrong | Back to a test author agent with the diagnosis |
| The approach is a dead end | A fresh implementer agent with the diagnosis, not the old reasoning |
| The plan is wrong or silent on a small point | The agent decides, you log it in plan.md's decisions |
| The plan is wrong in a way with architectural impact | Back to the plan stage for that part |
| Still failing | Mark failed; dependents are blocked; independent tasks carry on |

## After the last task
- If there are two or more tasks, start `engineering-loop:reviewer-agent` once on the whole branch diff against the whole
  plan ("branch review"): pieces that pass alone but conflict together, anything built that the plan does not contain.
  Pick the packs for the whole branch first (`... select_checks.py" diff --base [where the branch left the default
  branch]`) and give them to it; when that selection says "security reviewer agent: yes", start
  `engineering-loop:security-reviewer-agent` on the whole branch diff at the same time.
  Save each reply, unchanged and in full, to `[spec-folder]/.run/handoff/branch/findings-review.md` (the security reviewer's
  alongside it, as above) and run the same `findings` check on each.
- Run the full suite once more on the finished branch, and
  `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" verify-lock [spec-folder]` once more. Continue to
  verify. If any task is failed, stop and report.
