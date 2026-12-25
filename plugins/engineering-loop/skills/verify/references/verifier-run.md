# Verify step 4: starting the verifier

## What the verifier is given

Put a RUN-LOG line in its prompt (Run log, `run-log.md`; `stage=verify agent=verifier-agent`; the hook records the
start). Start it
with the spec folder's path (it writes `[spec-folder]/verify.md` there, never into the checkout), spec.md,
the path of a file with plan.md's coverage table and nothing else of the plan, the branch, the checkout folder, the settings file, the path of the Verify
sections' file, the path of `evidence.md`, the path of `templates/verify.md` (in the rules skill), and the
stamp line to put at the top of verify.md, build's `baseline.md` (when there is one) and the output of
`collect_run_summary.py red-runs [spec-folder]`.
When preflight.md has `Repeat new tests: k`, give it k.
It starts from
the spec's wording (verify.md names each requirement by ID only, `-` in its wording column).

## Another repo

To look at another repo (the checkout, the specs repo) the verifier runs the script, never `git -C`:
`python "[plugin scripts path]/loop_git.py" status [checkout folder]`,
`python "[plugin scripts path]/loop_git.py" diff-stat [checkout folder] [base commit] [head commit]` or
`python "[plugin scripts path]/loop_git.py" diff [checkout folder] [base commit] [head commit]` (the folder is a
work tree's top). Give it the script's path.

## Install, setup and test commands

The verifier runs install, setup and every test command for real in the checkout folder, with a
clean environment for the language: unset `PYTHONPATH`, `PYTHONHOME`, `NODE_PATH` and every `GIT_*` variable
(`env -u` or the shell's own), and use a virtual environment or install created inside the checkout, never the
original folder's. In an item session it runs each of them as
`python "[plugin scripts path]/run_in_checkout.py" --log [spec-folder]/.run/handoff/verify/[name].log [checkout folder] [command]`, never `cd` or `env` (`--log` keeps the whole output in that file and prints its last 40 lines):
the script runs, in the checkout, only a command the preflight allows, with that clean environment. Give it this script's path too. Through it the checkout's own `.venv/bin/python`, written that way, stands for an allowed `python` command, and an install step runs only when the preflight allows it. A setup step that downloads or generates code is trusted as far as the project's own install
is; say so in the record.

## Output and scratch copies

Test output, logs and its working files go to the spec folder's `.run/`, never into
either checkout's tree: run through `--log` they are saved already; anything else it saves with the Write tool, never a shell redirection, `cp` or `rm`, which an item
session is not allowed. It runs the program only through a command the project's preflight allows (`python -m [package] [arguments]` when
that is listed), never `python` and the path of the package's main file, and never a command the preflight does not
list; otherwise it relies on the tests' own runs. A scratch copy (to break a behaviour and see its test go red) is one changed file the Write tool makes
at its own path under `build/scratch/` in the checkout folder; it is never removed, `status` lists it as build output, and `clean` removes it with the checkout.
Its tests run through the same script, in any session: the project's test command with the copy's paths (it adds the
commit's other files, and runs only a command of the preflight or, with none, of the settings file); for Python: `python "[plugin scripts path]/run_in_checkout.py"
[checkout folder] python -m unittest discover -s build/scratch/tests -t build/scratch`. A fixed suite command
(npm's test script, an exact entry point) cannot be pointed at the copy: the verifier records that limit for the
requirement instead of running `cd` or the command directly.
