## `finish`
If the input is `finish [split]`, run only this. It starts no session, opens nothing and merges nothing.
1. From the production repo, run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" finish`, adding
   `--split [split]` when more than one split is started (it refuses and lists them; never pick one yourself). Exit 2 or a refusal: report its text, change nothing. Exit 1 means the split is incomplete or stopped (the reason
   is in `status.json`); the record is written when the branch is green and no blocking close finding is open, so
   carry on and say so. With a blocking close finding open for the branch head, `finish` prints `finish: refused` and
   writes no record, even on a green branch: report the finding, which the close review's fix or a person's
   `close_review.py accept-finding` settles, then run `finish` again.
2. `finish` checks every merged feature's commit against git, writes `project-verify.md` in the split folder (unless a
   current one stands, so a filled-in record is never overwritten), updates `status.json` and commits both. Read the
   record and `status.json`.
3. Tell the person, plainly: what the record proves (the suite on the branch tip, each feature's merged commit, checked
   by script) and what it only asserts (every line a session wrote and nothing ran; the human checks, which only they
   can do); which features are failed, parked or blocked and why.
4. Dispatch the finish-report sub-agent as `project-lead` step 4.1 describes it (its brief is only there) and show the
   person its report: the record check command, to run once the record is filled in, and the command that opens the
   pull request (the gate refuses the pull request without a current record).
