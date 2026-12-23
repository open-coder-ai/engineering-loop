# The specs repo and feature sessions

Why: every session shares one specs repo, its index and its refs.

- **"specs repo: ... writes the work tree, the index or a ref"**, stash, reset, rebase, clean, merge, cherry-pick:
  do not. Unstage only your own files (`git reset -- <files>`).
- **"git commit with no files named"**, `-a`, `-i`, `--amend`: name the files in a new commit:
  `git commit -m <message> -- <files in your feature folder>`.
- **"is outside this run's folder"**, "may not change feature": write, stage and commit only your own feature folder.
- **"working files, which are never committed"** (`.run/`): name the files to stage.
- **"is in the .git folder of the specs repo"**, a repository inside a specs repo, git `config`, `remote`, `init`,
  `gc`, `hook`, `submodule`, `worktree`: only read it.
- **"git push with force, delete..."**, "a refspec that writes a local branch": push and fetch in the plain form.
- **"feature checkout"**: stay on your feature's branch; restore single files, never switch.
- **"a feature session works only in its own checkout"**: use your own checkout.
- **"verify checkout"**: do not copy a repository into it, unpack into it, move it or remove it.
- **A push refused because the remote moved**: "git pull --no-rebase"; a conflict is the person's to settle.
