# What leaves the machine for good

Why: a published repository, package, release or secret cannot be taken back.

- **"public repository:", "gist:", "repository secret:", "workflow:"**: a person does it. Say in your report what is
  ready and what is needed.
- **"release:"**: a person publishes it, or the person writes `create release` under `Allowed without asking` in the
  loop's settings. You do not edit that line yourself.
- **"publish:"**: a person publishes, or writes `publish package` under `Allowed without asking`. `--dry-run` passes.
- **"claude plugin", "claude mcp" and "claude config"**: a person changes which plugins, hooks and servers run. `list`
  passes.
- **"install:"**: the plan's task names each new package in backticks before it is installed. Check the name's spelling.
  A package the task does not need is not added; anything else a person installs.
- **"token:"**: you never need it printed. `gh` and `git` sign in by themselves.
- **"secret file:"**: send a file without secrets, such as `.env.example`, or report that a person has to send it.

Reading passes: `gh repo view`, `gh release view`, `list` and `download`, `gh secret list`, `gh gist list` and `view`,
`gh workflow list` and `view`, `gh run`, `gh auth status`.
