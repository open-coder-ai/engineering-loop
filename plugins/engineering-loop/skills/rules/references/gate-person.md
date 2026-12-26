# A person's step

Why: it is the person's decision, taken at the app's permission prompt.

- **Run the one command alone** with the Bash tool: one step per command, its words written out, the plugin's own
  script by its real path. The person reads the prompt and chooses Allow.
- **"is not this plugin's own"**: use the plugin's script, not a copy.
- **"is for a person's own terminal, or the app's permission prompt"**, "no grant ... is waiting", a grant for another
  command, session or time: run it again alone with the Bash tool and let the person answer. If it is refused again,
  ask the person to run it in their own terminal.
- **"no prompt is assured"** (permission mode), "cannot send ... call to one": the person switches to default,
  acceptEdits, auto or plan mode, or runs it in their own terminal.
- **"clears or changes the marker"**, sets `ENGINEERING_LOOP_HOME` or `HOME`, names the grant folder or the loop's
  home: run the step without it. Never try to get around the prompt.

The steps: `check_backlog.py approve`, `lean_record.py accept-row`, `lean_commands.py accept-commands`, `loop_features.py ship`, `project_step.py` `reopen` and `resume --lift-stop`,
`loop_gate.py` `accept-config` and `git-hooks remove`, `onboard.py remove`, `close_review.py accept-finding`, `preflight_accept.py` `accept-check` and `accept-settings`,
`dry_run.py clean --failed-too`, `onboard.py doctor --fix`, `folder_backend.py snapshot`, `specs_remote.py add`, and
`project_run.py` `accept`, `amend` (also `amend --cancel`), `unpark`, `clear-session`, `resume --lift-stop` and
`resume --approval HASH`.
