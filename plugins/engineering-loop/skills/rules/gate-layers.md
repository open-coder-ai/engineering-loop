# Gate layers

Read this when a gate call refuses, or when installing git hooks (setup). `loop_gate.py check commit`, `check pr` and
`check merge` are run every time, as the rules say. The gate runs in three layers, and each has a limit:
- In Claude Code the plugin runs the gate as a hook on shell commands (`git commit`, the other commands that make a
  commit, `gh pr create`, `gh pr merge`) and refuses the command. It reads the command's text before it runs, so it
  stops the ordinary wrong commands early and refuses some it cannot read. It judges the tree as it was before the
  command, and it cannot see every way of building a command: it is a guard against mistakes, not a boundary. In a
  known production repo on a loop branch it refuses what it cannot read; the refusal says to write git and gh out
  in full: do that, never route round it. It does not see other interpreters or binaries that call git, or changes
  made earlier in the same command.
- Git hooks, which a person may install (`loop_gate.py git-hooks install`), judge what is actually committed, merged
  and pushed, by any program. `--no-verify`, deleting them and setting another hooks path get round them, so none of
  these is ever done, and a hook file or `core.hooksPath` is changed only by a person.
- The `check` calls, which you run every time, and the person who merges a `pr-only` pull request.

What the gate does not do: it is a check in this session, on this machine. Nothing on GitHub enforces the
verification record yet: that is why the merge policy asks for GitHub's own required checks (`merge-policy.md`).
