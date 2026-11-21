---
name: ship
description: Stage 5 of the engineering loop. Push the branch, open the pull request with gh, watch CI, fix CI failures, and merge when green according to the repo's merge policy. Use on its own to ship a verified branch.
argument-hint: "[spec number] [--pr-only]"
---

# Engineering loop: ship

**Inner loop of this stage.** You, the orchestrator agent, run it. It has no agents of its own; for fixes it borrows the implementer agent from the build stage (`../build/agents/implementer-agent.md`).

Load `engineering-loop:rules` first. You are the orchestrator agent.

1. **Finish the files.** Update the README, docs and changelog the change calls for (start
   `engineering-loop:implementer-agent` for anything beyond a few lines). Write `run-summary.md` with
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" write [spec-folder]`: it fills the tables of
   `templates/run-summary.md` from the run log. Read it against progress.md and what you saw in the run, correct
   the log and write again if a count is wrong, and fill in the fields left in brackets. Then remove `.run/`, and commit and push the specs repo.
2. **Rebase check.** Bring the branch up to date with the default branch; if there are conflicts, resolve them
   through an implementer agent and re-run the full suite yourself.
3. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check pr` and fix what it refuses. **Open the pull
   request** with `gh pr create`: title "[nnn] [title]"; body: goal, requirements with pass/fail,
   decisions made (low-confidence ones first), assumed items, "Not proven by the loop", tests run with counts, and a
   link to the spec folder in the specs repo (its URL when the specs repo has a remote, otherwise its path). Link the issue with "Closes #n" when the work came from one.
4. **Watch CI** with `gh pr checks --watch`. On a failure: read the failing job's log, give the real output to an
   implementer agent for the task it belongs to, re-run the affected tests locally yourself, push. At most three
   rounds. Never disable or skip a check. Where Chock is at the
   repo level its CI gate is one of the checks: a refusal there is fixed like any other failure, by changing the code, never the policy.
5. **Merge by policy** (the settings file, overridden by `--pr-only`):
   - `auto`: run `... loop_gate.py" check merge` first; when it passes, every check is green and verify passed
     with no "fail", squash-merge with `gh pr merge --squash
     --delete-branch`. If branch protection requires a review, enable auto-merge and report that it waits on review.
   - `pr-only`: leave the pull request open and green.
6. **After merge.** Pull the default branch, confirm the suite passes there, close the issue if it did not close
   itself. Write the result (merged, with the pull request number) into `run-summary.md` and commit the specs repo. Do not publish, release or deploy unless the settings file allows it.
7. Report as the `engineering-loop:run` skill says.
