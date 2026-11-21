---
name: build
description: Stage 3 of the engineering loop. Build the tasks in plan.md on the feature branch, tests first, with separate agents writing tests, writing code and reviewing, and every test really run. Use on its own to build or resume a planned spec.
argument-hint: "[spec number]"
---

# Engineering loop: build

**Inner loop of this stage.** You, the orchestrator agent, run it. Its agents are in `agents/` beside this file: test author agent, implementer agent, builder agent, reviewer agent.

Load `engineering-loop:rules` first. You are the orchestrator agent. Here you never write or fix code or tests: you start
agents, run things, check, route and commit.

## For each task whose "After" tasks are done
1. **Check the task against the plan.** Read the task, its approach sections and coverage rows. Where they differ,
   the plan's approach and coverage rows win; correct the hand-off and note it.
2. **Choose the path** from the sizing block (rules: small or full).
3. **Tests first.**
   - Full: start `engineering-loop:test-author-agent`.
   - Small: start `engineering-loop:builder-agent` and ask for tests only.
   Run the new tests yourself. They must fail because the behaviour is missing, not because of setup errors.
   Then lock them, and note the commit the task started from:
   - Small: commit them, "[nnn] T[nn] tests: title". That commit is the lock.
   - Full: the tests stay uncommitted, so record them:
     `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" record --manifest specs/[nnn]-[slug]/.run/handoff/T[nn]/tests-lock.json`.
4. **Code.**
   - Full: start a fresh `engineering-loop:implementer-agent`.
   - Small: continue the same builder agent; it may not touch the committed tests.
5. **Check it yourself.** Run the task's tests, then the whole suite (unit, integration, and end-to-end where the
   task touches them), lint and type checks; read the real output. Then run both scripts and read their output:
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py" check --commit [tests commit]` (small) or
     `... check --manifest specs/[nnn]-[slug]/.run/handoff/T[nn]/tests-lock.json` (full). A changed test file is a
     wrong report: it goes back to the same agent to restore, as a fix round.
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_sizing.py" specs/[nnn]-[slug]/plan.md T[nn] --base [commit the task
     started from]`. "EXCEEDED" means escalate small → full. It sees only what paths show; a changed public
     interface inside an ordinary source file is yours to find.

   Then confirm by reading the diff that test files are unchanged since they were handed over and that the diff
   stays inside the task and its sizing block; escalate if it does not. Confirm new dependencies resolve and install.
6. **Review.** Start `engineering-loop:reviewer-agent` with the diff, the task, its approach sections and coverage rows,
   and two lines: "security check: on/off" (on when the diff touches input handling, auth, secrets, file or network
   access, or dependencies) and "tests and code by: one agent / separate agents". Confirm each finding's file and
   line exist.
7. **Fix rounds**, at most three, by the same implementer or builder agent, from the findings file or the real
   output of a failed check. Re-run step 5; re-review only what changed.
8. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit` and read its output; a refusal goes to
   the same agent as a fix round. **Commit** "[nnn] T[nn]: title", update progress.md, and record the task in the run log (`collect_run_summary.py
   record ... task`, with the declared and actual file counts `check_sizing.py` printed) beside the agents,
   findings, wrong reports caught and rounds already recorded.

## When a guardrail refuses
A Chock refusal at a tool call or at commit is handled as the rules say: its text goes to the same agent as a fix
round; one that needs a person parks the task. Never commit with hooks skipped. Record policy, agent and rounds.

## When a task keeps failing
Write a short diagnosis in `.run/handoff/T[nn]/diagnosis.md`, then route once:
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
- Run the full suite once more on the finished branch. Continue to verify. If any task is failed, stop and report.
