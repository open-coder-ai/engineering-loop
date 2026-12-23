# Verify step 4: how the verifier runs commands

In the commands below, `${CLAUDE_SKILL_DIR}` is the verify skill's own folder: write its path out, as the commands in SKILL.md show it.

## Another repo

To look at another repo (the checkout, the specs repo) the verifier runs the script, never `git -C`:
`python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" status [checkout folder]`,
`python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" diff-stat [checkout folder] [base commit] [head commit]` or
`python "${CLAUDE_SKILL_DIR}/../../scripts/loop_git.py" diff [checkout folder] [base commit] [head commit]` (the folder is a
work tree's top). Give it the script's path.

## Install, setup and test commands

The verifier runs install, setup and every test command for real in the checkout folder, with a
clean environment for the language: unset `PYTHONPATH`, `PYTHONHOME`, `NODE_PATH` and every `GIT_*` variable
(`env -u` or the shell's own), and use a virtual environment or install created inside the checkout, never the
original folder's. In an item session it runs each of them as
`python "${CLAUDE_SKILL_DIR}/../../scripts/run_in_checkout.py" --log [spec-folder]/.run/handoff/verify/[name].log [checkout folder] [command]`, never `cd` or `env` (`--log` keeps the whole output in that file and prints its last 40 lines):
the script runs, in the checkout, only a command the preflight allows, with that clean environment. Give it this script's path too. Through it the checkout's own `.venv/bin/python`, written that way, stands for an allowed `python` command, and an install step runs only when the preflight allows it. A setup step that downloads or generates code is trusted as far as the project's own install
is; say so in the record.
