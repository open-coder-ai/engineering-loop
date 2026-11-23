---
name: plan
description: Stage 2 of the engineering loop. Turn spec.md into plan.md (approach, logged decisions, requirement coverage, sized tasks) using an explorer agent, a planner agent and a plan challenger agent. Use on its own to plan or re-plan a spec.
argument-hint: "[spec number]"
---

# Engineering loop: plan

**Inner loop of this stage.** You, the orchestrator agent, run it. Its agents are in `agents/` beside this file: explorer agent, planner agent, plan challenger agent.

Load `engineering-loop:rules` first. You are the orchestrator agent. You do not write the plan and you do not choose between
options; the planner agent does both and logs every decision.

1. **Explore.** Start `engineering-loop:explorer-agent`. It cannot write files: its whole reply is the current
   state; save it, unchanged and in full, to `[spec-folder]/.run/handoff/current-state.md` with one write. Skip it
   for quick work where the spec already names the files; record "explorer: skipped".
2. **Plan.** Start `engineering-loop:planner-agent` with spec.md, current-state.md, `templates/plan.md` and the
   folder of check packs (`checks/` in the rules skill) → `plan.md` with approach, decisions (options rejected, why,
   confidence), coverage table (exact requirement wording, tests to write), risks, and tasks each with a sizing
   block, a risk and the areas it touches. Each task's tests go in test files that no other task's tests are added to:
   a shared test file changes a locked hash and forces a correction. Documentation, README and
   changelog changes the work calls for are tasks in the plan: nothing is added to the production repo after verify.
   Run `begin` before each agent in this stage (`python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py"
   begin [spec-folder] --stage plan --agent [name] --model [model, or inherit]`: the budget check and the `start`
   record in one call; exit 1: start nothing) and `end` after each return (`... collect_run_summary.py" end
   [spec-folder] --stage plan --agent [name] --model [model, or inherit]`, with `--tokens`), fix-round re-runs included.
   When the planner agent chooses different files than the spec's Size line names, it updates that line, through
   the spec stage's re-read rule, and the spec critic agent reads the changed lines again.
2a. **spec.md changed?** If it changed since the spec stage, the spec critic agent reads the changed requirements
   again before this stage goes on.
3. **Guardrail forecast.** Check the plan's forecast table yourself against `chock status`: every task touching CI
   workflows, tests being removed, agent or MCP configuration, or adding dependencies is listed. Items only a
   person can clear join the batch in the next step.
3a. **Architectural questions.** If the planner agent marked any decision "architectural impact: yes", ask the user
   once, in one batch, with its recommendation (or assume, with `--no-questions`).
4. **Check it yourself.** Run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder] --stage plan` and read its output: a
   missing ID, an extra ID or changed wording is a finding for the planner agent; a "warning:" about a file the
   spec's Size line names and the plan does not is not a refusal: the planner agent updates the Size line.
   Then count requirement IDs in spec.md against the coverage table (one for one, wording identical). Every requirement lands in a task. Every file the plan names exists or is marked "new". Every sizing
   block is complete and unknowns are "yes". Task order has no cycles. Every document the change makes untrue has a
   task that corrects it.
4a. **Check packs.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan [spec-folder]/plan.md`
   and compare it with each task's "Risk" and "Checks" line. An area the selection finds and the task does not
   list, a listed area the approach does not answer, or a task touching security, data, a public interface or
   infra that is marked "normal" or "small", is a finding for the planner agent.
5. **Challenge.** Run `begin` for it with `--findings-file [spec-folder]/.run/handoff/findings-plan.md` (the one file
   it may save; `-round2` for a second round), then start `engineering-loop:plan-challenger-agent` (skip for quick work) with spec.md, plan.md and the
   pack files for the areas step 4a found. It checks coverage, attacks the approach, confirms each sizing block,
   checks each pack's Plan section is answered, and cold-reads each task.
   The agent cannot write files: save its reply, unchanged and in full, before acting on it, with one call, the
   reply as a whole on stdin: `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" save-findings
   [spec-folder] [spec-folder]/.run/handoff/findings-plan.md`, then `... collect_run_summary.py" end [spec-folder]
   --stage plan --agent plan-challenger-agent --model [model, or inherit] --findings-file
   [spec-folder]/.run/handoff/findings-plan.md` (add `--tokens`). Never retype, rewrite, shorten or reorder the reply,
   and never overwrite an earlier round's file (`findings-plan-round2.md`, `-round3`). `save-findings` checks every
   line and the count and writes the file; a refusal wrote nothing: save the reply again, in full. It proves the
   count, not the wording.
6. **Fix.** Findings go to the same planner agent, at most two rounds; re-challenge only what changed.
7. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage plan`: it
   lists every task of plan.md "not-started". Commit plan.md. Continue to build.
