---
name: verify
description: Stage 4 of the engineering loop. A fresh verifier agent proves every requirement in spec.md against the exact commit that will be shipped, by running the tests and reading the code, and writes a stamped verify.md. Use on its own to verify a branch against its spec.
argument-hint: "[feature]"
---

# Engineering loop: verify

Load `engineering-loop:rules` first, and `models.md`, `check-packs.md`, `run-log.md` and `evidence.md` beside it. You are the
orchestrator agent. The agents that built the code take no part here. Finding `[spec-folder]` when this stage is used on its own: see "A stage used on its own" under the spec folder in the rules skill.

Verification is about one commit. It is run on the final candidate, and run again whenever the candidate changes.

1. **Bring the branch up to date first.** `git fetch`, then merge the default branch (an item: its project branch, `project-mode.md`, Stages in item mode) into the branch with a merge
   commit (never rebase pushed history). Conflicts go to an implementer agent (before the pull request is open; once it is open, ship step 4 aborts and reports). After a conflicted merge, run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base HEAD^1` on the merge commit and start the
   reviewer agent, and the security reviewer agent when the checks select it, on that diff before step 2, each with
   `begin` before and `end` after (Run log, `run-log.md`). Their findings go to an implementer agent as a fix round
   (recorded as the run log says) and count in the two-cycle bound; a clean merge needs no review. Do not run the suite here: the verifier
   runs it once in the fresh checkout (step 4). Nothing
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
   branch] --section Verify` (`git merge-base HEAD [default branch]`; an item: the project branch): its output is the Verify section of each pack.
   `begin` (the rules, Run log; `--stage verify --agent verifier-agent`). Then start
   `engineering-loop:verifier-agent`
   with the spec folder's path (it writes `[spec-folder]/verify.md` there, never into the checkout), spec.md,
   plan.md's coverage table, the branch, the checkout folder, the settings file, the Verify
   sections it printed, the path of `evidence.md`, the path of `templates/verify.md` (in the rules skill), and the
   stamp line to put at the top of verify.md, build's `baseline.md` (when there is one) and the output of
   `collect_run_summary.py red-runs [spec-folder]`.
   To look at another repo (the checkout, the specs repo) the verifier runs the script, never `git -C`:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" status [checkout folder]`,
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" diff-stat [checkout folder] [base commit] [head commit]` or
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" diff [checkout folder] [base commit] [head commit]` (the folder is a
   work tree's top). Give it the script's path.
   When preflight.md has `Repeat new tests: k`, give it k.
   Give it nothing else from the build: no loop notes, no agent findings. It verifies **every** requirement, starting from
   the spec's wording, and runs install, setup and every test command for real in the checkout folder, with a
   clean environment for the language: unset `PYTHONPATH`, `PYTHONHOME`, `NODE_PATH` and every `GIT_*` variable
   (`env -u` or the shell's own), and use a virtual environment or install created inside the checkout, never the
   original folder's. In an item session it runs each of them as
   `python "${CLAUDE_SKILL_DIR}/../../scripts/run_in_checkout.py" [checkout folder] [command]`, never `cd` or `env`:
   the script runs, in the checkout, only a command the preflight allows, with that clean environment. Give it this script's path too. Through it the checkout's own `.venv/bin/python`, written that way, stands for an allowed `python` command, and an install step runs only when the preflight allows it. A setup step that downloads or generates code is trusted as far as the project's own install
   is; say so in the record. Test output, logs and its working files go to the spec folder's `.run/`, never into
   either checkout's tree: it saves them with the Write tool, never a shell redirection, `cp` or `rm`, which an item
   session is not allowed. It runs the program only through a command the project's preflight allows (`python -m [package] [arguments]` when
   that is listed), never `python` and the path of the package's main file, and never a command the preflight does not
   list; otherwise it relies on the tests' own runs. A scratch copy (to break a behaviour and see its test go red) is a file the Write tool makes
   under `build/scratch/` in the checkout folder; it is never removed, `status` lists it as build output, and `clean` removes it with the checkout.
   Its tests run through the same script with a command that names the copy, which runs only when the preflight
   allows a command it starts with; for Python: `python "${CLAUDE_SKILL_DIR}/../../scripts/run_in_checkout.py"
   [checkout folder] python -m unittest discover -s build/scratch/tests -t build/scratch`. A fixed suite command
   (npm's test script, an exact entry point) cannot be pointed at the copy: the verifier records that limit for the
   requirement instead of running `cd` or the command directly.
   When it returns, run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" status [checkout folder]`. A
   non-zero status discards the result ("setup or tests changed candidate files; verify again"): nothing is stamped,
   and the checkout is kept as evidence. A zero status still lists the build output it allowed (`build/`, `dist/`,
   `target/`, `node_modules/`, a `.pyc` beside its tracked source); put what it lists in the record as what setup
   produced. `clean` removes only a checkout `prepare` recorded.
5. **Check it yourself.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" check [spec-folder]` and read
   its output; it is the one record check (form, then the stamp: current commit, spec and lock file) and the same
   decision the gate makes. Do not read `templates/verify.md`; the check says what is wrong. A refusal goes back to
   the same verifier agent as a fix round; a report your check shows wrong is recorded on that return
   (`--wrong-report`), and the refusal as a refusal. Then re-run the full suite once yourself, in the checkout
   folder, and compare with the output the verifier agent recorded (this and the verifier's run are the only two
   suite runs of a verify cycle), and open the tests and code lines it cites; a red test is "pre-existing" in verify.md only when its failing line equals
   its failing line in `baseline.md`; any other red test is a regression, and every red test is when `baseline.md` is
   absent. A red suite never passes: the requirement a red test proves is a "fail". Then
   `end` that return (`--wrong-report` as above).
5a. **Diff evidence.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/diff_evidence.py" [where the branch left the
   default branch] [commit] --repo [checkout folder] --out [spec-folder]/.run/handoff/branch/yagni-evidence.md`. With
   `0 items listed` go on to step 6. Otherwise start `engineering-loop:reviewer-agent` (`begin` before and `end` after,
   `--stage verify`, `--findings-file .run/handoff/branch/findings-evidence.md`; Run log, `run-log.md`) with that
   file and the branch diff command. Every numbered item needs one answer, `fix` or `keep: <reason>`; the count of
   answers must equal the count of items. An item with no answer, or `keep:` with no reason, goes back to the same
   reviewer agent as a fix round. An item answered `fix` is a scope finding (step 6).
6. **Decide by the result, not by judgement:**
   - all pass → commit verify.md and continue to ship;
   - any fail, or a scope finding → back to the plan stage: the planner agent is also given each failed requirement's failing output and the line it cites, so the fix task's approach names the cause; the planner agent adds one fix task per failed
     requirement (sizing block, risk, approach); then run plan step 4 (`check_coverage.py --stage plan`) on the
     amended plan.md and have the plan challenger agent check only the new tasks, as the plan stage says; you write
     none. Then the build stage builds them, then this whole stage again with a **fresh**
     verifier agent, and record the cycle (step 8). After the second failed cycle stop and report to the person: there is
     never a third;
   - "cannot tell" (only a production environment or a person could show it) (with `item.json` it fails the item) → it keeps its reason in verify.md and
     goes in the pull request body under "Not proven by the loop". The run continues to a pull request, and the
     loop never merges that pull request itself: a person decides.
6a. With `item.json`, "Stages in item mode" in `project-mode.md` adds the rule tests and the Project rules table.
7. If Chock is at the repo level, run `chock check` and record the result in verify.md; a failure is a "fail".
8. Record the findings and cycles for the run summary, run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" progress [spec-folder] --stage verify
   --cycle [n] --verification current` with n the number of this cycle (1, then 2), and commit the specs repo. At the end of a completed, passing cycle whose evidence is saved, run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/verify_checkout.py" clean [checkout folder]`. After a failure, an
   interruption or a non-zero status, keep the checkout, record its path in progress.md and tell the person where it
   is: never remove evidence of a failure.

**Verifying again.** When the record goes stale (the rules, rule 4), run steps 1 to 8 again with a fresh verifier
agent. Never copy an earlier result forward.

<!-- never:begin generated by tools/gen_never.py -->
**Never:**
- Edit or delete the status, approval, item or tests-lock files directly (the loop's scripts write them): refused by the gate.
- Change a locked test or fixture outside a new tests commit or a recorded correction (the tests are the spec): refused by the gate.
- Approve a pull request (a person reviews): refused by the gate.
- Post a commit status or check run, or resolve a review thread, through the API (only CI and people report those): refused by the gate.
- Mark a requirement pass when no test proves it (pass needs evidence): refused by the gate.
<!-- never:end -->
