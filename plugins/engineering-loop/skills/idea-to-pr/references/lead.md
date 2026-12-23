# Intake, step 11: lead the project

11. **Lead the project.** After `approve` passed: `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py"
    verify-approval [specs repo]/[project]/[split]`, then the same `verify-approval` for each approved
    `[specs repo]/[project]/[split]/[feature]`, then `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" check [specs repo]/[project]/[split]`
    from the production repo; report each `fail` and stop on one. A `fail` of check 7 (outside programs), 8 (keys) or 11
    (the agent probe) that the person decides to accept for this split is recorded, with their name and reason, by
    `python [plugin scripts path]/preflight_accept.py accept-check [specs repo]/[project]/[split] --check [N] --by [name] --reason [why]`,
    run with the Bash tool as one command, every word written out: the person's Allow at the app's permission prompt is
    the acceptance, Deny records nothing. It holds for this approval only; `preflight.py check` then passes that check as
    "accepted by [name]: [reason]" and still stops on every other `fail`. On every `pass` or `skipped` load `engineering-loop:project-lead` and
    follow it from its step 1 with this split folder and the person's four model answers: you lead the features from this session, each through
    `project_step.py` (`start`, `tip`, run --feature [feature], `resume`, `finish`, each with --split [split] as the lead
    skill says). The person's steps stay as they are (the approvals, the tests-lock
    `unpark` at the prompt, and the final pull request), and the lead skill says what to do on each exit, a stop and a
    cut-off command. When no feature is left it ends at `finish` (this skill's `finish` section).
