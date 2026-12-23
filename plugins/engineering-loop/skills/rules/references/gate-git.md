# git options and settings

Why: a git setting or option can name a program git runs, or move where git writes, and the gate reads neither.

- **"skips git hooks"** (`--no-verify`, `-n`, `core.hooksPath`): run it without.
- **"git setting ... names a command git runs"**, "names a command git or a program runs" (editors, pagers, ssh,
  filters, credential helpers, aliases starting `!`, and variables such as `GIT_EDITOR`): run the command without the
  setting. An editor or pager set to `true`, `:`, `cat` or nothing passes (`GIT_EDITOR=true git commit`).
- **A git command with a `VAR=value` assignment before it**: drop the assignment.
- **"git config" refused**, "git -c" of a key, "the loop's git settings may only be changed by a person", "core.bare",
  "include.path": run the command without it. A setting a person wants is theirs to set. In a specs repo,
  `git config --get`, `--get-all`, `--get-regexp` and `--list` are reads and pass.
- **"git remote" add, rename, remove or set-url**: a person changes remotes.
- **"git -C with -c"**, `--git-dir`, `--work-tree`, `--namespace`, "git -C of a .git folder", "git -C with a $": name
  the repo with `-C` and a plain folder, and drop the rest.
- **"--output", "--ext-diff", "--no-index", a path outside the repo**: a look at changes writes nothing and reads only
  the repo.
- **"--upload-pack, --receive-pack or --exec"**, "of a URL or a path": name a remote the repo has, such as `origin`.
- **"git commit -F, --file or --template of a file outside the repo"**: give the message with `-m`, a heredoc
  (`git commit -F - <<'EOF'`) or a file in the repo.
- **"--template"** on clone or init, "a key that runs a command ... in the new repo": leave it out.
- **"with an option the gate cannot read"**: write the option out in full.
