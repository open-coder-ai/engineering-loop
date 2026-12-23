# Step 4: judge and finish

1. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" finish` and read its exit and its record as steps 1
   to 3 of the idea-to-pr skill's `finish` section say (its step 4 is the sub-agent below). For a split `finish` also closes the split at that head: no feature
   runs after it until the person reopens it (`project_step.py reopen`, run at the permission prompt). `finish` refuses (exit 1, the open row named in `stopped`) and closes nothing while a blocking close-review row is open for that head; fix it and review again, or a person runs `close_review.py accept-finding` for the row. A split with no close review begun is not asked.
   After it exits 0 or 1, dispatch one sub-agent with a fresh context:
   - It reads only status.json and project-verify.md of the split.
   - It writes finish-report.json in your scratch folder: complete (true when every item is merged), items (item,
     state, reason), test_changes (each locked test change an agent approved, from the items in status.json: item,
     file, approved_by, from, to) and next: the project_verify.py check command, then the command that opens the final pull request
     (base the default branch, head the project branch, body file the record), for the person to run. When incomplete, it says a person must read the
     record before any pull request.
   Tell the person the report. It opens nothing and merges nothing; the gate refuses a stale record.
2. Add the overlaps you found (see the step 2 paragraph) under a `## Overlaps` heading at the end of `project-verify.md`,
   one row `| Feature | Overlap |` for each pair, and leave the heading out when there are none.
3. The judging step: start one fresh sub-agent that ran no feature, and give it the record `project-verify.md`, the
   production repo on the project branch and `project-mode.md`. It judges each row the record leaves to the final
   session's verifier agent from the code and the tests (pass, fail or cannot tell, each with a reason) and writes
   them in the record. Commit the judged record in the specs repo, by file, then run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/project_verify.py" check [project folder]` (layout 1; a split: its folder)
   and fix what it refuses.
4. Tell the person what idea-to-pr `finish` step 3 says, and print the commands of the finish report (4.1) for them to run. For a split, the person's steps only, never yours
   unless they allow that exact line at the prompt: python [plugin scripts path]/project_step.py reopen --split [split]
   --repo [production repo] opens a finished split again; python [plugin scripts path]/loop_features.py ship [split]
   --repo [production repo], after the final pull request merged, ends the split.
5. Notice the merge yourself; never wait to be told. Once the final pull request is open, find its number with
   `gh pr list --repo [owner/repo] --head [project branch] --state all --json number,state` and watch its state with one
   read-only command, together with your status line (step 2). In Claude Code start the Monitor tool on
   `while ! gh pr view [N] --repo [owner/repo] --json state --jq .state | grep -qxE 'MERGED|CLOSED'; do sleep 240; done; gh pr view [N] --repo [owner/repo] --json state,mergedAt`
   (it prints once, when the state leaves OPEN); elsewhere run `gh pr view [N] --repo [owner/repo] --json state,mergedAt`
   every few minutes. `gh api repos/[owner]/[repo]/pulls/[N]` as a plain GET reads the same. Nothing else touches the
   pull request: never merge it, approve it, comment on it, close it, edit it or call a `gh api` write (-X POST, PUT,
   PATCH or DELETE, or any -f or -F field).
   - `MERGED`: carry on as if the person had told you: step 6, then run `tip` as step 1 says.
   - `CLOSED` and `mergedAt` null: say in one line that it was closed without a merge, run nothing more and stop.
   - `OPEN`, or a command that fails: nothing changed; keep the status line going and read again.
6. After the final pull request merged into the production repo's main (step 5 saw `MERGED`, or the person tells you),
   bring their local clone up to date yourself, once and without asking. Run
   `git -C [production repo] branch --show-current` and `git -C [production repo] status --porcelain`. Only when the first prints `main` and the second prints nothing, run
   `git -C [production repo] pull --ff-only`. Otherwise run nothing and say in one line why: the clone is on [branch] or
   holds uncommitted changes. If the pull is refused, say that in one line too. Never another form of `pull`, never
   `--rebase`, `checkout`, `stash` or `reset` to make it possible, and never on any other branch or repo.

The person's steps are the ones `person_step.py` lists: approve the split and its features (the prompt), lift a park
(the prompt), and open and merge the final pull request. Others exist only for a fault: `accept`, lifting a stop the person
made (`resume --lift-stop`), and clearing a killed run's launch (`clear-session`). For a split, `reopen` and `ship` open and
end it again, and for a split a run has started, `amend`, `amend --cancel` and `resume --approval HASH` change what was approved.
