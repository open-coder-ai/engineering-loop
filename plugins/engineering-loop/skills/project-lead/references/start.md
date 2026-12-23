# Step 1: approve, check and start

Intake and approval are the `engineering-loop:idea-to-pr` skill's steps 1 to 10: follow them there when the split or a
feature has no `approval.json`, so the person approves at the app's permission prompt. Then, as its step 11 says, run
`python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" verify-approval [project]/[split]`, the same for each
approved `[project]/[split]/[feature]`, and
`python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" check [specs repo]/[project]/[split]`; report each `fail` and stop on one. Also tell the person every `skipped` line of check 5, with its reason, at
start, resume and finish alike: it says GitHub confirmed no required status check, so whether CI runs on the final
pull request is theirs to confirm; it blocks nothing. In
a dry run, which says it is a sandbox and names its preflight (`dry_run.py preflight [project]`), run that preflight in
place of `preflight.py check` (it takes the project folder or a split's, and a dry-run sandbox of either layout): the real one asks GitHub, CI and a live agent, which a sandbox has none of, and its
FAILs there say nothing about the split. Tell the person which guardrail packs the approved preflight's `Packs:` segment chose (none written means every pack; `none` means no scan packs, and the record says so); the person chose them at intake (idea-to-pr step 8). Tell the person what the idea-to-pr step 10 summary tells them, with one
change: you lead the features from this session, and each one reaches the project branch only through
`project_step.py run`. Then run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" start`, for a split with
--split [split] added (start never guesses the split), and with `--model-explore [m] --model-write [m] --model-review [m] --model-lead [m]`:
the person's answers from intake (`models.md`; no answer, no start: ask, never fill one in). `resume` uses the answers
the run recorded. Exit 1 or 2: report it as it stands and stop. Exit 0: go on to step 2.
