---
name: plan
description: Stage 2 of the engineering loop. Turn spec.md into plan.md (approach, logged decisions, requirement coverage, sized tasks) using an explorer agent, a planner agent and a plan challenger agent. Use on its own to plan or re-plan a spec.
argument-hint: "[spec number]"
---

# Engineering loop: plan

Load `engineering-loop:rules` first, and `models.md`, `check-packs.md`, `guardrails.md` and `findings-format.md` beside it. You are the
orchestrator agent. You do not write the plan and you do not choose between options; the planner agent does both and
logs every decision. The plan is the design that build implements and decides nothing of (the rules, The plan decides),
so it must leave nothing for build to guess. Run `begin` before each agent of this stage and `end` after each return, as the rules say
(`--stage plan`, fix-round re-runs included).

1. **Explore.** Start `engineering-loop:explorer-agent`. It cannot write files: its whole reply is the current
   state; save it, unchanged and in full, to `[spec-folder]/.run/handoff/current-state.md` with one write. Skip it
   for quick work where the spec already names the files; record "explorer: skipped".
2. **Plan.** Start `engineering-loop:planner-agent` with spec.md, current-state.md, `templates/plan.md`, the path of
   `findings-format.md` and the folder of check packs (`checks/` in the rules skill) → `plan.md` with approach,
   decisions (options rejected, why, confidence), coverage table (exact requirement wording, tests to write), risks,
   and tasks each with a sizing block, the path, a risk, the check packs, its test files and its interfaces. If the
   planner agent changes the spec's Size line, spec.md has changed: the rules say what follows.
3. **Guardrail forecast.** Check the plan's forecast table yourself against `chock status`: every task touching CI
   workflows, tests being removed, agent or MCP configuration, or adding dependencies is listed. Items only a
   person can clear join the batch in the next step.
3a. **Architectural questions.** If the planner agent marked any decision "architectural impact: yes", ask the user
   once, in one batch, with its recommendation (or assume, with `--no-questions`). With `item.json`: no question; the
   inputs and park conditions are in "Stages in item mode" in `project-mode.md`.
4. **Check it yourself, with one call.** Run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder] --stage plan` and read its output: a
   missing ID, an extra ID, changed wording, an incomplete sizing block, a task order with a cycle, a test file two
   tasks share, a missing Interfaces line, or a Checks line or risk that differs from what the files select is a
   finding for the planner agent; a "warning:" about a file the spec's Size line names and the plan does not is not a
   refusal: the planner agent updates the Size line. It prints the pack files the challenger gets. You repeat none of
   these checks by hand.
5. **Challenge** (skip for quick work). Run `begin` with `--findings-file [spec-folder]/.run/handoff/findings-plan.md`
   (the one file it may save; `-round2` for a second round), then start `engineering-loop:plan-challenger-agent` with
   spec.md, plan.md, the path of `findings-format.md` and the pack files step 4 printed. It attacks the approach,
   confirms each sizing block is not understated, checks each pack's Plan section is answered, and cold-reads each
   task: a guess is blocking. Save its reply as the rules say (Saving a reply):
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" save-findings [spec-folder]
   [spec-folder]/.run/handoff/findings-plan.md`, then `... collect_run_summary.py" end [spec-folder] --stage plan
   --agent plan-challenger-agent --model [model, or inherit] --findings-file [spec-folder]/.run/handoff/findings-plan.md`
   (add `--tokens`).
6. **Fix.** Findings go to the same planner agent as a fix round, at most two; re-challenge only what changed. A PLAN
   GAP from build, or a failed requirement from verify, comes here too: the planner agent amends or adds only the
   tasks concerned, the challenger checks only those, and step 4 runs again.
7. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage plan`: it
   lists every task of plan.md "not-started". Commit plan.md. Continue to build.
