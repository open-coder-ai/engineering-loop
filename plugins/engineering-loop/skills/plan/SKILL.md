---
name: plan
description: Stage 2 of the engineering loop. Turn spec.md into plan.md (approach, logged decisions, requirement coverage, sized tasks) using an explorer agent, a planner agent and a plan challenger agent. Use on its own to plan or re-plan a spec.
argument-hint: "[spec number]"
---

# Engineering loop: plan

Load `engineering-loop:rules` first, and `models.md`, `check-packs.md`, `guardrails.md` and `findings-format.md` beside it. You are the
orchestrator agent. You do not write the plan and you do not choose between options; the planner agent does both and
logs every decision. Run `begin` before each agent of this stage and `end` after each return, as the rules say
(`--stage plan`, fix-round re-runs included).

1. **Explore.** Start `engineering-loop:explorer-agent`. It cannot write files: its whole reply is the current
   state; save it, unchanged and in full, to `[spec-folder]/.run/handoff/current-state.md` with one write. Skip it
   for quick work where the spec already names the files; record "explorer: skipped".
2. **Plan.** Start `engineering-loop:planner-agent` with spec.md, current-state.md, `templates/plan.md`, the path of
   `findings-format.md` and the folder of check packs (`checks/` in the rules skill) → `plan.md` with approach,
   decisions (options rejected, why, confidence), coverage table (exact requirement wording, tests to write), risks,
   and tasks each with a sizing block, a risk and the areas it touches. Each task's tests go in test files that no
   other task's tests are added to: a shared test file changes a locked hash and forces a correction. If the planner
   agent changes the spec's Size line, spec.md has changed: the rules say what follows.
3. **Guardrail forecast.** Check the plan's forecast table yourself against `chock status`: every task touching CI
   workflows, tests being removed, agent or MCP configuration, or adding dependencies is listed. Items only a
   person can clear join the batch in the next step.
3a. **Architectural questions.** If the planner agent marked any decision "architectural impact: yes", ask the user
   once, in one batch, with its recommendation (or assume, with `--no-questions`). With `item.json`: no question; the
   inputs and park conditions are in "Stages in item mode" in `project-mode.md`.
4. **Check it yourself.** Run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder] --stage plan` and read its output: a
   missing ID, an extra ID or changed wording is a finding for the planner agent; a "warning:" about a file the
   spec's Size line names and the plan does not is not a refusal: the planner agent updates the Size line.
   Every file the plan names exists or is marked "new". Every sizing block is complete and unknowns are "yes". Task
   order has no cycles. Every document the change makes untrue has a task that corrects it.
4a. **Check packs.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan [spec-folder]/plan.md`
   and compare it with each task's "Risk" and "Checks" line. An area the selection finds and the task does not
   list, a listed area the approach does not answer, or a task touching security, data, a public interface or
   infra that is marked "normal" or "small", is a finding for the planner agent.
5. **Challenge** (skip for quick work). Run `begin` with `--findings-file [spec-folder]/.run/handoff/findings-plan.md`
   (the one file it may save; `-round2` for a second round), then start `engineering-loop:plan-challenger-agent` with
   spec.md, plan.md, the path of `findings-format.md` and the pack files for the areas step 4a found. It checks
   coverage, attacks the approach, confirms each sizing block, checks each pack's Plan section is answered, and
   cold-reads each task. Save its reply as the rules say (Saving a reply):
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" save-findings [spec-folder]
   [spec-folder]/.run/handoff/findings-plan.md`, then `... collect_run_summary.py" end [spec-folder] --stage plan
   --agent plan-challenger-agent --model [model, or inherit] --findings-file [spec-folder]/.run/handoff/findings-plan.md`
   (add `--tokens`).
6. **Fix.** Findings go to the same planner agent as a fix round, at most two; re-challenge only what changed.
7. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage plan`: it
   lists every task of plan.md "not-started". Commit plan.md. Continue to build.
