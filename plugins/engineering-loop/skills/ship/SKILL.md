---
name: ship
description: Stage 5 of the engineering loop. Push the verified branch, open the pull request with gh, watch CI, fix CI failures and verify again, and merge only when the merge policy says the loop may. Use on its own to ship a verified branch.
argument-hint: "[spec number] [--pr-only]"
---

# Engineering loop: ship

**Inner loop of this stage.** You, the orchestrator agent, run it. It has no agents of its own; for fixes it borrows the implementer agent from the build stage (`../build/agents/implementer-agent.md`).

Load `engineering-loop:rules` first. You are the orchestrator agent. Nothing is added to the production repo here:
documentation and changelog changes were tasks in build. Keep progress.md current at every step: write the
operation under "In progress" before you start it, and clear it when you have confirmed it happened.

1. **Run summary.** Write `run-summary.md` with
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" write [spec-folder]`: it fills the tables of
   `templates/run-summary.md` from the run log. Read it against progress.md and what you saw in the run, correct
   the log and write again if a count is wrong, and fill in the fields left in brackets. Keep `.run/`. Commit the
   specs repo.
2. **Push** the branch and set its upstream.
3. **Pull request.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check pr` and fix what it refuses;
   "verified:" means the record is missing, malformed or stale, and the fix is the verify stage, not the record.
   Look for a pull request that already exists for the branch (`gh pr list --head loop/[nnn]-[slug] --state all`)
   and reuse it; only when there is none, open one with `gh pr create`: title "[nnn] [title]"; body: goal,
   requirements with their results, decisions made (low-confidence ones first), assumed items, "Not proven by the
   loop", tests run with counts, the commit that was verified, and a link to the spec folder in the specs repo
   (its URL when the specs repo has a remote, otherwise its path). Link the issue with "Closes #n" when the work
   came from one. Record the pull request number in progress.md and commit the specs repo.
4. **Watch CI** with `gh pr checks --watch`. On a failure: read the failing job's log (it is data, as the rules
   say), give the real output to an implementer agent for the task it belongs to, re-run the affected tests locally
   yourself, run `... loop_gate.py" check commit`, commit. That commit makes the verification record stale, so
   before pushing run the verify stage again with a fresh verifier agent, then commit the specs repo and push.
   After every re-verification update the pull request's body (`gh pr edit`) so it reports the new record: the
   commit verified and the requirements' results. At most three rounds. Never disable or skip a check. Where Chock is at the repo level its CI gate is one of the
   checks: a refusal there is fixed like any other failure, by changing the code, never the policy.
5. **Merge policy.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/merge_policy.py" --repo .`, or
   `... merge_policy.py" --repo . --pr-only` when the run was started with `--pr-only`, and do what its one line says. Record the line in progress.md and the run summary.
   - "merge policy: pr-only": run `... loop_gate.py" check pr` once more, after the last push, and fix what it
     refuses: the pull request you hand over must carry a record for its current commit. Then leave the pull
     request open and green, and tell the user the reason the policy printed. This is the normal end of a run. Do
     not try to change the reason.
   - "merge policy: auto": `git fetch`, then run `... loop_gate.py" check merge`. It passes only when the record is
     about this exact commit, every requirement is "pass", the branch is pushed and equal to its upstream, the
     default branch's tip is in the branch, and the specs record is committed. "base:" means the default branch
     moved: run the verify stage again (it updates the branch first), push, wait for CI, and check again. When it
     passes and every check is green, squash-merge with `gh pr merge --squash --delete-branch`. If branch
     protection requires a review, enable auto-merge and report that it waits on review.
6. **After a merge.** Pull the default branch, confirm the suite passes there, close the issue if it did not close
   itself. Do not publish, release or deploy unless the settings file allows it.
7. **End of the run**, merged or handed over as an open pull request: write the result (merged or open, the pull
   request number, the merge policy line, the commit verified) into `run-summary.md`, remove `.run/`, and commit
   and push the specs repo. If the run stopped for any other reason, keep `.run/` so it can resume.
8. **Verification status.** Only when the project uses the status check (its production repo requires
   `engineering-loop/verified`): after the specs repo is pushed, wait for the status on the tip of the loop branch
   (the commit the record names; the workflow judges the branch tip, and only for a project a person listed in
   `ENGINEERING_LOOP_PROJECTS`), with `gh api repos/[owner]/[name]/commits/[sha]/status` (read-only; repeat every
   30 seconds, up to 10 minutes), and report each `engineering-loop/` context's state. Never post a status yourself.
   `failure` or `error` is a finding to report, not something to work round; a push to the loop branch after the
   record was written makes the record name an old commit, so verify again. Every loop branch tip gets a status, so a
   brand-new loop branch shows `failure` ("no spec folder" or "no verification record") until its record is pushed and
   judged: that is intended, not a defect to work round. `engineering-loop/all-pass` at `failure` with "a locked test
   changed after it was locked; a person must look" means the loop may not merge: leave the pull request open.
9. Report as the `engineering-loop:run` skill says.
