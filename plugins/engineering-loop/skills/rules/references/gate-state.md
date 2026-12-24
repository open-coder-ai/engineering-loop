# The loop's own files and protected settings

Why: these files are the record the gate and the driver trust, or they configure every later session.

- **"loop's own state", "loop state", "driver record", a state file** (`status.json`, `status.md`, `approval.json`,
  `tests-lock.json`, `item.json`, `run-log.jsonl`, `engineering-loop.md`, `.production-key`): never write, move or
  delete it, nor a folder that holds it; the loop's scripts write it. To copy one out, name the file alone as the
  source. A person accepts a hand edit with `python [plugin scripts path]/project_run.py accept --repo <repo>`.
- **"loop settings"** (the saved links, the loop's home, grants, records, `loop_paths.py set` while a project exists):
  leave them; do not run git in the loop's home, and do not link to it. A person changes them.
- **"is given another meaning in this line"** (a function, an alias, `PATH`): run the read in a call of its own.
- **"account git config"**: the person's own git config is theirs. Writing `user.name` or `user.email` passes.
- **"protected record: this command names ... and also holds"**: read the record in a command of its own (`cat`,
  `ls`, `stat`, git's log), with no remover, writer, loop or variable on the same line.
- **"is not changed by an agent"** (`.git/config`, git hooks, `.claude/settings.json`): a person changes it.
- **"is in the engineering-loop plugin this gate runs from"**: only read it. Writes belong in the plugin's own
  repository on a branch that is not an item's.
- **"changed from ... to"**, "has read this repo's protected settings before": a person decides. Run the
  `accept-config` command the refusal prints, alone, with the Bash tool; the person reads the prompt and chooses Allow.
