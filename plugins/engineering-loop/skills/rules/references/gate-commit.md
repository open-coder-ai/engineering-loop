# Commit, pull request and merge checks

Why: what reaches a pull request must be specified, tested, verified and free of secrets.

- **"tests locked"**: restore the file. A locked test changes only through a recorded correction, locked before it is
  committed (its commands: the build skill's `references/tests-first.md`, the last point), and then verification runs
  again. Only a file no tests lock holds ("differs from the tests commit") changes by a new `test: [nnn] T[nn] tests: ...` commit.
- **"secret files"**: unstage or remove them. A person may commit one outside the loop.
- **"commit message line"**, "pull request ... line": remove the link to an agent session or the co-author trailer
  that names a model.
- **"spec first"**: write `spec.md` and `plan.md` first.
- **"loop files"**: move them to the specs repo (`loop_paths.py show` prints where).
- **"verified:"**: run the verify stage, then check again.
- **"remote:"**: push or pull so local and remote are at the verified commit.
- **"base:"**: fetch; bring the branch up to date with a merge commit, verify again, push, check again.
- **"item base"**: the pull request goes into the project branch; in project mode an item opens none.
- **"item approval", "split approval", "feature approval", "project approval"**: restore the file from the specs repo,
  or park the item or feature. Only a person approves.
- **"specs repo: ... not committed"**: commit it in the specs repo. "left by an interrupted write": remove it, do not
  commit it. "one number, one folder": take the next number.
- **"final pull request"**: use the branch of this project's split.
