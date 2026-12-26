# Setup: step 5, git hooks

Part of `engineering-loop:setup`.

Recommended; only with the person's yes.
The loop's gate also runs in Claude Code as a hook that reads the text of the agent's shell commands before they run.
That hook is a guard against mistakes, not a boundary: it judges the tree as it was before the command and cannot see
every way of building a command. Git hooks in the production clone judge what is actually committed, merged and
pushed, by any program, so they are the local enforcement; recommend them. They are still not a guarantee:
`--no-verify` skips them, and an agent that can write files can delete them or set another hooks path. With `--no-questions` skip this step and record "not asked".
- Show the state first: `python [plugin scripts path]/loop_gate.py git-hooks status`.
- On a yes, run `python [plugin scripts path]/loop_gate.py git-hooks install`. It writes `pre-commit`, `commit-msg`, `pre-merge-commit` and
  `pre-push` in the clone's own hooks folder, never changes `core.hooksPath` and never touches a tracked file. It
  refuses to replace a hook it did not write and says which file: tell the person, who chains it themselves. Do not
  delete or edit it.
- They are silent off a `loop/` branch and where the loop knows no specs repo for the clone, except that `commit-msg`
  refuses a message with a model co-author trailer or an agent-session link on any branch. When the plugin moves to
  another version they find it there. Where it is gone they say so in one line and let git go on; where it is there
  without its gate they refuse on a `loop/` branch, and the person runs install again.
- Taking the loop out is the person's step: `onboard.py remove` (hooks, saved link; `--notes` for the
  notes folder and its exclude line) or `loop_gate.py git-hooks remove` (the hooks alone). Run it only when they ask; the app asks them.
