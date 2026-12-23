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
    `project_step.py` (`start`, `tip`, run --feature [feature] or, only in a layout-1 project until P8 migrates it,
    `run --item [W00N]` as a background command, `resume`, `finish`, each with --split [split] as the lead
    skill says), and you start no feature session's work yourself. Do not start the driver's own loop, `project_run.py start`. The person's steps stay as they are (the approvals, the tests-lock
    `unpark` at the prompt, and the final pull request), and the lead skill says what to do on each exit, a stop and a
    cut-off command. When no feature is left it ends at `finish` (this skill's `finish` section). The person's steps are: read and approve
    the split and its features (the prompt), approve a park (the prompt), and open and merge the final pull request, which
    you never do; for a fault, lifting a stop and clearing a killed run's launch; for a split, `accept`, `reopen`, `ship`,
    and for a started split `amend`, `amend --cancel` and `resume --approval HASH` (each at the app's permission prompt).

A person can scan a commit range with the guardrail packs at any time, in their own terminal:
`python "${CLAUDE_SKILL_DIR}/../../scripts/guard_scan.py" scan --repo [production repo] --base [sha] --head [sha]
--packs [packs]`; the index of packs is `guardrails/packs.json`. Every pack ships report-only, and no feature session runs it.

At merge the run step itself runs the guard scan on every commit of each feature, from the plugin's own directory with the
plugin's own pack index, outside any session. The preflight's `Guard scan: report | enforce | off` line (report when
absent) sets what that does: report records the findings and refuses nothing, enforce parks the feature on a blocking
finding, on a file or submodule the scan did not read, and whenever the scan did not run, off runs no scan.
`Guard scan required: yes` makes report park a feature whose scan did not run too; otherwise report merges it and the
status, the run summary and the project record say `guard scan: not run`. Do not run the scan in a feature session.
