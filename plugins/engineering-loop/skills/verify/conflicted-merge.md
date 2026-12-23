# Verify step 1: a conflicted merge

In the commands below, `${CLAUDE_SKILL_DIR}` is the verify skill's own folder: write its path out, as the commands in SKILL.md show it.

Conflicts go to an implementer agent (before the pull request is open; once it is open, ship step 4 aborts and reports). After a conflicted merge, run
`python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base HEAD^1` on the merge commit and start the
reviewer agent, and the security reviewer agent when the checks select it, on that diff before step 2, each with
a RUN-LOG line (Run log, `run-log.md`; the hook records the start and the return). Their findings go to an implementer agent as a fix round
(recorded as the run log says) and count in the two-cycle bound.
