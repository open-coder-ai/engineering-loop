# Gate layers

Read this when a gate call refuses, or when installing git hooks (setup). `loop_gate.py check commit`, `check pr` and
`check merge` are run every time, as the rules say. The gate runs in three layers, and each has a limit:
- In Claude Code the plugin runs the gate as a hook on shell commands (`git commit`, the other commands that make a
  commit, `gh pr create`, `gh pr merge`) and refuses the command. It reads the command's text before it runs, so it
  stops the ordinary wrong commands early and refuses some it cannot read. It judges the tree as it was before the
  command, and it cannot see every way of building a command: it is a guard against mistakes, not a boundary. In a
  known production repo on a loop branch it refuses what it cannot read; the refusal says to write git and gh out
  in full: do that, never route round it. What it cannot read is a program or subcommand built at run time, a script
  it cannot open, and `eval` or `sh|bash|zsh -c` whose script is built only from `$(...)`, backticks or `$VAR`.
  It also reads the commands that `git bisect run`, `git submodule foreach`, `git difftool -x` and
  `git -c core.fsmonitor=` run. It does not see other interpreters or binaries that call git, or changes made earlier
  in the same command.
- In a known production repo, whatever branch is checked out, it also refuses a commit-making command (`commit`,
  `merge`, `pull`, `cherry-pick`, `revert`, `am`, `rebase`, `filter-branch`, `replay`) when HEAD is detached or on a
  branch that is not a loop branch while a `loop/NNN-` branch exists, because no rule judges that commit (a
  `--ff-only` pull or merge makes none and passes). It refuses to rewrite, move or delete a loop branch (`git branch
  -f|-m|-M|-d|-D`, `checkout -B`, `switch -C`, `symbolic-ref`, `update-ref`, a fetch into it, a push to it from any
  other branch), and `gh alias set|import|delete` and `gh config set`, which change what later commands mean.
- Everywhere, because no agent approves a pull request, it refuses `gh pr review --approve` (or `-a`) and a
  `gh api` or GraphQL review write with `event=APPROVE`.
- Git hooks, which a person may install (`loop_gate.py git-hooks install`), judge what is actually committed, merged
  and pushed, by any program. `--no-verify`, deleting them and setting another hooks path get round them, so none of
  these is ever done, and a hook file or `core.hooksPath` is changed only by a person.
- The `check` calls, which you run every time, and the person who merges a `pr-only` pull request.

What the gate does not do: it is a check in this session, on this machine. Nothing on GitHub enforces the
verification record yet: that is why the merge policy asks for GitHub's own required checks (`merge-policy.md`).
