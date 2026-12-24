# The gate cannot read the command

Why: the gate judges the command's text before it runs, so what it cannot read it refuses.

- **"cannot read this command; write git and gh out in full"**, or a program, subcommand, ref, method or endpoint
  "built at run time" or "from a variable or a substitution": write each word out literally, one plain command.
- **"runs a command the gate does not see, or puts a reader's output where the gate's rules look"**: run the inner
  command first, as its own call, and put what it printed into this command as plain text. A commit message goes in
  with `git commit -F - <<'EOF'` or a file in the repo; text for a file goes in with the Write tool.
  Also refused this way: a command that defines a function or alias, sources a file, or sets `PATH`, `IFS`, `ENV` or
  `BASH_ENV` while it holds a substitution. Do that in a command of its own.
- **"-c is given arguments after its script"**, "a shell reads its commands from a pipe, a here-string or a file it
  writes", "xargs runs a shell or eval": run the commands directly, not through `sh -c`, `eval` or `xargs`.
- **"runs a script later"** (`at`, `batch`): run it now, as a command of its own.
- **"... command or process substitutions and the gate reads at most"**, "the hook's time is used up": split the
  command into smaller ones. The same for **"did not finish checking this command within"**; there also name the files
  instead of a pattern that matches a great many.
- **A wrapper word the gate cannot read**, or a push through a word it cannot read: drop the wrapper and run the plain
  command.
- **A PowerShell call refused** ("reads only Bash commands"): run it with the Bash tool.
