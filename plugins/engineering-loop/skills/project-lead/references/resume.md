# Step 3: after a crash, a cut-off command or a new session

When a background `run` ended without its own exit (its time limit, or the tool ended it), or this is a new session
on a started split, run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" resume`. It reconciles
`status.json` with git (a feature whose run died is put back to ready and named), refuses while an earlier feature session still runs (wait for it, then run `resume` again) and
names what is left. If `status.json` was deleted, the refusal ("no status file") names `project_run.py accept`, which restores the specs repo's last copy: a person's step, passed on as the skill's musts say for a refusal that names a person's command. It is a refusal, not a recorded stop. Then run `tip` and carry on at step 2 from `status.json`; every step refuses out of order, so a
refusal tells you the state, not a fault to work around. A refusal that names `clear-session` means a killed `run`
left a session launch on record, and only the person clears it: say which feature, then run
`python [plugin scripts path]/project_run.py clear-session --item [W00N] --repo [production repo]` (layout 1 only;
for a split `--feature [feature]`) written out the same way, so the person allows it at the prompt. It refuses while that run or
session is still alive; never delete a file in the loop's home to get past it. Then `resume` again.
