# Gate refusals: which file to read

The gate refused your command. Find your words below and read that file before you try anything else.

A refusal is the answer. Never reach the same effect another way, never `--no-verify`, never remove or repoint a hook.
Where only a person may do it, say in your report what is needed and stop. The gate is best effort: a command it does
not refuse is not thereby allowed.

| Words in the refusal | Read before anything else |
| --- | --- |
| "cannot read this command", "built at run time", "from a variable or a substitution", "substitutions", "a shell reads its commands", "runs a script later", "hook's time is used up", "PowerShell" | `references/gate-unread.md` |
| "git push", "git send-pack", "default-merge", "onto the default branch", "a loop branch", "git ... rewrites", "--refmap" | `references/gate-push.md` |
| "git config", "git setting", "git -c", "git -C", "--git-dir", "--template", "--output", "VAR=value assignment", "core.bare", "skips git hooks", "git remote", "git commit -F", "an option the gate cannot read" (not a push) | `references/gate-git.md` |
| "A gh", "gh pr", "gh api", "gh alias", "gh config", "GraphQL", "cannot tie", "which branch this pull request is" | `references/gate-gh.md` |
| "public repository:", "gist:", "repository secret:", "release:", "workflow:", "token:", "secret file:", "publish:", "claude plugin", "claude mcp", "claude config", "install:" | `references/gate-leaks.md` |
| "loop settings", "loop state", "driver record", "loop's own state", "account git config", "protected record", "engineering-loop plugin this gate runs from", "protected settings", "changed from", "is not changed by an agent" | `references/gate-state.md` |
| "tests locked", "secret files:", "commit message", "spec first", "loop files", "verified:", "remote:", "base:", "item base", "approval:", "final pull request", "quick path", "number, one folder" | `references/gate-commit.md` |
| "project branch", "in an item session", "set in the command", "gate by hand", "hook is run by the app", "inside a git folder", "preflight.py repo" | `references/gate-project.md` |
| "specs repo:", "feature checkout:", "verify checkout:", "a feature session works only in" | `references/gate-specs.md` |
| "person step:", "This is a person's step", "a person's own terminal", "one person's step", "grant" | `references/gate-person.md` |
| "a branch only the loop makes", "cannot read the repo", "cannot read its settings", "core.worktree is set", "folder mode", "git identity", "dry run", "cannot check", "could not" | `references/gate-repo.md` |
| Installing git hooks, or which layer refused | `references/gate-hooks.md` |

## The bar for a new refusal

Before you propose a new gate rule or blocking check, read `references/gate-new-refusal.md`.
