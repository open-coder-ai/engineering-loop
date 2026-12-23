# Setup step 1: no git repository, or no commit yet

Part of `engineering-loop:setup`.

- **The folder is not a git repository** (`git rev-parse --is-inside-work-tree` does not print
  `true` there): ask once, as one question with two answers, and say git is the recommended one. With `--no-questions`, choose neither: report that
  the folder is not a git repository.
  - *git init* (recommended): run `git init` in the folder and carry on as for any git repository. Git keeps the
    guards that read commits, merges and pushes: the gate's refusals to push or merge into the default branch, the
    git hooks of step 5, and the tests lock that a commit records.
  - *folder mode*: the other answer (`SKILL.md`, step 1).
  A git repository is not asked this: git mode stays the default and nothing here changes for it.
- **A production repo with no commit yet** (`git rev-parse --verify HEAD` fails: a `git init` or an empty `--new`
  repo): run `python "${CLAUDE_SKILL_DIR}/../../scripts/ignore_build_output.py" --repo <production repo>` and say what
  it printed. It appends the language's build-output lines (Python: `__pycache__/`, `*.pyc`) to `.gitignore` when they
  are missing, and nothing else. This is ordinary build-output hygiene, not loop content, so "nothing of the loop is
  written into the production repo" (step 2, step 6) still holds. Include `.gitignore` in the repo's first commit.
