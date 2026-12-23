# Pushes and branches

Why: a person merges into the default branch, and what a remote holds is never rewritten.

- **"an agent never forces a push or deletes a remote branch"** (`-f`, `--force*`, `--mirror`, `--prune`, `--delete`,
  a `+` or `:branch` refspec, also from push settings): make a new commit and push normally. In an item session this
  holds in every repo. A delete or a force is a person's.
- **"git push with a word the gate cannot read"**: write the push out literally, for example the branch's name in
  place of `"$BRANCH"`. The same for a `VAR=value` before git, and for a push run by `xargs` or `parallel`.
- **"git push to ... an address"**, settings or a remote change that move where the push goes: push to a remote the repo
  has, by name, with no `-c` of a url.
- **"git push with an option the gate cannot read"**: write the option out in full.
- **"default-merge"**, "onto the default branch": push your loop branch and open a pull request; a person merges. In an
  item session also never switch to, commit on, or move the default branch; stay on the item's loop branch.
- **"a loop branch is pushed only from its own branch"**: check that branch out, then push.
- **"rewrites ...: a loop branch and the default branch move only by commits the gate judges"**, "takes the tree of":
  commit on the branch itself. Never delete or reset a loop branch; a person does that.
- **"--refmap"**: fetch without it, or name each refspec.
- **A push after a switch or `git worktree add` in the same command**: switch in one command, push in the next, naming
  the branch.
