# Ship step 5: run the close security review

Start `engineering-loop:close-security-reviewer-agent`, its RUN-LOG line with
`findings=[spec-folder]/.run/handoff/close/findings-close-security.md` and `head=[the commit it reviews]`,
with only the merge base with the default branch and the command that prints the whole change
(`git diff [merge base]..HEAD`; it reads it, you never paste it), the spec's requirements and constraints, the Code
and Review sections of the security pack and of the dependencies pack when a dependency changed
(`python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff ... --section Code --section Review --only security,dependencies`) and the path of
`findings-format.md`. It returns its findings as its reply and you save it as build step 6 does (`save-findings --file` (script `collect_run_summary.py`; full command in `run-log.md`, Saving a reply), which also records its `end`; `-round2`, `-round3`
for a later round, named on that round's RUN-LOG line), and on a later round also its earlier file; no other agent's
findings.

Then go back to ship step 5 for what to do with the findings.
