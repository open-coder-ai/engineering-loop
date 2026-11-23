---
name: verify
description: Stage 4 of the engineering loop. A fresh verifier agent proves every requirement in spec.md against the exact commit that will be shipped, by running the tests and reading the code, and writes a stamped verify.md. Use on its own to verify a branch against its spec.
argument-hint: "[spec number]"
---

# Engineering loop: verify

**Inner loop of this stage.** You, the orchestrator agent, run it. Its agent is in `agents/` beside this file: verifier agent.

Load `engineering-loop:rules` first. You are the orchestrator agent. The agents that built the code take no part here.

Verification is about one commit. It is run on the final candidate, and run again whenever the candidate changes.

1. **Bring the branch up to date first.** `git fetch`, then merge the default branch into the branch with a merge
   commit (never rebase pushed history). Conflicts go to an implementer agent. Run the full suite yourself. Nothing
   is committed to the production branch after this step without verifying again.
2. **Check out the commit.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" prepare`. It makes a
   fresh checkout of the current commit outside the working tree, with none of its staged, unstaged or untracked
   files, and prints `checkout: [folder]` and `commit: [sha]`. Everything below runs in that folder, never in the
   original checkout. If the host cannot make it, or it refuses (a submodule, or a symbolic link that leaves the
   checkout), every requirement is "cannot tell" with that reason, never a pass.
3. **Stamp.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" stamp [spec-folder]`. It prints the
   header line for the current commit, spec.md and the lock file. Never write or edit that line by hand. If the
   branch's HEAD is no longer the checkout's `commit`, discard this run and start again at step 2.
4. **Verify.** Pick the check packs for the whole branch:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base [where the branch left the default
   branch]` (`git merge-base HEAD [default branch]`). Check the budget and record the start in one call (on exit 1
   start nothing: no `start` is recorded): `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" begin
   [spec-folder] --stage verify --agent verifier-agent --model [model, or inherit]`. Then start
   `engineering-loop:verifier-agent`
   with spec.md, plan.md's coverage table, the branch, the checkout folder, the settings file, the pack
   files it printed, and the stamp line to put at the top of verify.md.
   Give it nothing from the build: no loop notes, no agent findings. It verifies **every** requirement, starting from
   the spec's wording, and runs install, setup and every test command for real in the checkout folder, with a
   clean environment for the language: unset `PYTHONPATH`, `PYTHONHOME`, `NODE_PATH` and every `GIT_*` variable
   (`env -u` or the shell's own), and use a virtual environment or install created inside the checkout, never the
   original folder's. A setup step that downloads or generates code is trusted as far as the project's own install
   is; say so in the record. Test output, logs and its working files go to the spec folder's `.run/`, never into
   either checkout's tree.
   When it returns, run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" status [checkout folder]`. A
   non-zero status discards the result ("setup or tests changed candidate files; verify again"): nothing is stamped,
   and the checkout is kept as evidence. A zero status still lists the build output it allowed (`build/`, `dist/`,
   `target/`, `node_modules/`, a `.pyc` beside its tracked source); put what it lists in the record as what setup
   produced. `clean` removes only a checkout `prepare` recorded.
5. **Check it yourself.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" check [spec-folder]` and
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder]` and read their output. Both read
   verify.md by the same rules: exactly one row per requirement and no others; a result that is exactly pass, fail
   or cannot tell; a pass that names a test file that exists (or `command:` and the command) and quotes the runner's line showing
   the tests passed, with no failure or error count and not zero passed; a reason for a fail or a cannot tell;
   and a record about the current commit, spec and lock file. A refusal goes back to the same verifier agent; a
   report your check shows wrong is recorded on that return (`--wrong-report`), and the refusal as a refusal. Then
   re-run the full suite yourself, in the checkout folder, and compare with the output the verifier agent recorded,
   and open the tests and code lines it cites. Then record that return: `... collect_run_summary.py" end [spec-folder]
   --stage verify --agent verifier-agent --model [model, or inherit]` (add `--tokens`, and `--wrong-report` as above).
   Sending a refusal back to the same verifier agent resumes it: `begin` before, and `end` after its next return, as
   for any other run.
6. **Decide by the result, not by judgement:**
   - all pass → commit verify.md and continue to ship;
   - any fail, or a scope finding → back to the build stage with a new fix task per failed requirement (the plan's
     tasks section gains T[nn] entries), then this whole stage again with a **fresh** verifier agent, with its own
     `start` and `agent` records. At most two cycles;
   - "cannot tell" (only a production environment or a person could show it) → it keeps its reason in verify.md and
     goes in the pull request body under "Not proven by the loop". The run continues to a pull request, and the
     loop never merges that pull request itself: a person decides.
7. If Chock is at the repo level, run `chock check` and record the result in verify.md; a failure is a "fail".
8. Check that every verifier run has one `start` and one `agent` record (the run summary is refused
   otherwise), record the findings and cycles for the run summary, run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage verify
   --verification current`, and commit the specs repo. At the end, on pass, fail or interruption alike, run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" clean [checkout folder]`. On a failure, or a
   non-zero status, keep the checkout and tell the person where it is: never remove evidence of a failure.

**Verifying again.** A commit to the production branch after this stage (a CI fix, another update from the default
branch), a change to spec.md or a change to the lock file makes the record stale, and the gate refuses the pull
request and the merge. Run steps 1 to 8 again with a fresh verifier agent. Never copy an earlier result forward.
