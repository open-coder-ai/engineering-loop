# Ship step 8: end of a run handed over as an open pull request

Write the summary again, so CI fix rounds and agents recorded since step 1 are counted: run
`python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" write [spec-folder] --result [open, the pull request number, the
merge policy line, the commit verified] --ci-state [state] --ci-detail [runs, failures fixed] --left-open [the
left-open list]` (`--ci-state` is `passed` only when a CI run passed, `not-run` with the reason when CI did not run,
else `unknown`; no sub-agent: the counts are `write`'s, the task rows and refusal table are already filled; a
task committed since step 1 is the one thing to add by hand); keep the log: run `python "${CLAUDE_SKILL_DIR}/../../scripts/keep_run_log.py" [spec-folder]` (`run-log-ship.md`,
Kept log), and if it exits 2 commit nothing, keep `.run/` and tell the person; commit the specs repo with the kept
log; then delete `.run/` with `python "${CLAUDE_SKILL_DIR}/../../scripts/keep_run_log.py" [spec-folder] --remove-run` (it
refuses until the kept log is committed; the gate refuses a shell delete of `.run/` only from the production repo, so use only this, never `rm` in the specs repo) and push.
