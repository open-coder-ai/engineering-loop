# gh commands

Why: reviewing, commenting, closing, approving and merging are a person's.

- **"A gh pr review", "comment", "close", "reopen", "ready", "lock", "unlock", "A gh issue ...", "A gh api ... is
  refused", "A gh api graphql"**, an approval, a commit status or check run, resolving a review thread: a person does
  it. Put what is needed in your report.
- **"A gh pr update-branch"**: merge main into your own checkout with a merge commit and push, or report that the pull
  request is behind.
- **"A gh pr edit with an option other than"**: only `--title`, `--body` and `--body-file` (with `-R`) pass.
- **A gh api write the gate cannot read** (body from stdin or a file written in the same command, a method or endpoint
  from a variable): write the file in an earlier command and write the method and endpoint out.
- **"which branch this pull request is", "is not the branch checked out here", "ties to a branch"**: run from that
  branch and name the pull request by its number.
- **"gh alias", "gh config set"**: a person changes gh's settings.
- **"its base branch more than once", "item base", "changes the pull request's base"**: name the base once; a loop
  branch's pull request stays on its base, and an item's goes into the project branch.

Reading passes: `gh pr view`, `gh pr list`, `gh pr checks`, `gh issue list` and `view`, `gh run`, `gh api` as a GET.
