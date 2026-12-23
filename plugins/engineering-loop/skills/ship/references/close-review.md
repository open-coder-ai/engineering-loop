# Ship step 5: run the close security review and act on it

Start `engineering-loop:close-security-reviewer-agent`, its RUN-LOG line with
`findings=[spec-folder]/.run/handoff/close/findings-close-security.md` and `head=[the commit it reviews]`,
with only the merge base with the default branch and the command that prints the whole change
(`git diff [merge base]..HEAD`; it reads it, you never paste it), the spec's requirements and constraints, the Code
and Review sections of the security pack and of the dependencies pack when a dependency changed
(`python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff ... --section Code --section Review --only security,dependencies`) and the path of
`findings-format.md`. It returns its findings as its reply and you save it as build step 6 does (`save-findings --file` (script `collect_run_summary.py`; full command in `run-log.md`, Saving a reply), which also records its `end`; `-round2`, `-round3`
for a later round, named on that round's RUN-LOG line), and on a later round also its earlier file; no other agent's
findings.

Then test each blocking finding as build step 6
does, and list every finding, blocking or not, in the pull request body. `check pr` (step 6) refuses while a blocking close finding is open for
the head: `close_review.py check` names each row. So you never hand over a pull request with one that is neither
fixed nor reported to the person: fix it with an implementer agent as step 4 does (at most three rounds, then
verify, push, watch CI for the new head (step 4) and review the new whole diff, and run a close review for the new head), or stop and report it.
