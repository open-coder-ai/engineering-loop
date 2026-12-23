# Setup: the reference path, steps 1 and 2

Part of `engineering-loop:setup`. `...` stands for the script folder of the commands in `SKILL.md`.

## 1. The repo
- `--new <name> --template <owner/template>`: create the repo from the template with
  `gh repo create <name> --template <owner/template> --private --clone`, and work in it. A template that already has
  Chock committed gives a new project repo-level guardrails with no manual step.
- Otherwise work in the current repo. Confirm `git` works and find the default branch. Test GitHub access with a real
  call, never `gh auth status` (it reports no login where a proxy supplies the credential):
  `gh api "repos/[owner]/[repo]" --jq .full_name`, with the owner and name from the `origin` remote. Both must match
  `^[A-Za-z0-9._-]+$`; if either does not, stop and report it, and never put it in the command. When the call fails,
  report its own error text as the reason GitHub is not reachable. Skip the call when `origin` is not on
  github.com or there is no `origin`.
- **The folder is not a git repository** (`git rev-parse --is-inside-work-tree` does not print
  `true` there): ask once, as one question with two answers, and say git is the recommended one. With `--no-questions`, choose neither: report that
  the folder is not a git repository.
  - *git init* (recommended): run `git init` in the folder and carry on as for any git repository. Git keeps the
    guards that read commits, merges and pushes: the gate's refusals to push or merge into the default branch, the
    git hooks of step 5, and the tests lock that a commit records.
  - *folder mode*: ask the person which folder will hold the loop's own state files (approval.json,
    tests-lock.json; their specs folder, which may be outside the project folder), then run `python
    "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" set --folder <folder> --specs-folder <specs folder>`. Show the
    person the notice it prints, word for word, and tell them to keep the anchor it names: the loop's checks mean
    nothing without it. Say that folder mode finds a change to their files at a stage end and refuses none when it is
    written; the hook refuses only a write to the loop's own state files in the specs folder and a delete of a folder
    holding them. Setup always asks for the specs folder: `set --folder <folder>` refuses without one. Also say that the guards named under *git init* are absent in it. Then stop and report: the steps after this one need a
    git repository in the production folder. In a plain folder that has folder mode recorded,
    `loop_paths.py set --specs <folder>`, `loop_paths.py identity`, `loop_gate.py git-hooks status` and
    `loop_gate.py git-hooks install` each exit 0, "not applicable in folder mode", and make nothing, and
    `onboard.py status` says folder mode is recorded (exit 0) instead of asking about git again.
    Say that folder mode is recorded and that the specs repo, the settings file and the git hooks are not set up for
    a plain folder yet. Run none of them and do not work round the refusal.
  A git repository is not asked this: git mode stays the default and nothing here changes for it.
- **A production repo with no commit yet** (`git rev-parse --verify HEAD` fails: a `git init` or an empty `--new`
  repo): run `python "${CLAUDE_SKILL_DIR}/../../scripts/ignore_build_output.py" --repo <production repo>` and say what
  it printed. It appends the language's build-output lines (Python: `__pycache__/`, `*.pyc`) to `.gitignore` when they
  are missing, and nothing else. This is ordinary build-output hygiene, not loop content, so "nothing of the loop is
  written into the production repo" (step 2, step 6) still holds. Include `.gitignore` in the repo's first commit.

## 2. Where the specs go
Nothing of the loop is written into the production repo. Specs, plans, verify records, run summaries, working files
and this project's settings go to a **specs repo** the person names. One specs repo can serve many projects, each
in its own folder.
1. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show` in the production repo. If it prints a
   specs repo, use it.
2. If none is set, ask the person once which repo to use: the folder of a clone, or `owner/name` to clone (clone it
   beside the production repo, never inside it). Then save it:
   `... loop_paths.py" set --specs [folder]`; add `--default` if they want it for all their projects, `--name` to
   choose this project's folder name.
3. With `--no-questions`, or if the person names none, use a local one:
   `... loop_paths.py" set --specs ~/.engineering-loop/specs --init`. Say in the report that it has no remote and so
   exists only on this machine.
4. The link is kept in the person's own folder (`~/.engineering-loop/repos.json`), in neither repo. A session on
   another machine needs it set again, or `ENGINEERING_LOOP_SPECS` in its environment.
