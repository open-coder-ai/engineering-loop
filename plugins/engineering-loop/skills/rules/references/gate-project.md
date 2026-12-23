# The project branch, steps and item sessions

Why: the run step checks an item before it moves the project branch, and reads its own records and settings.

- **"a project branch (project/*) moves only through"**: run `project_step.py run`. Never commit on, merge, rewrite,
  delete or push a project branch, by git or by gh. Also refused there: ref files in a git folder, settings that decide
  which ref a later command writes, a changed or added remote, and a git subcommand that is not git's own.
- **"with ENGINEERING_LOOP_... set in the command"**: run the step without setting it (as a prefix, `env`, `export`
  or `unset`).
- **"in an item session ..."** (`git commit --amend`, a move of HEAD off commits, `difftool`, `mergetool`,
  `filter-branch`, the default branch): make a new commit on the item's loop branch; compare with git's diff.
- **"preflight.py repo"** in an item session: it is for intake, in the person's own session; leave it.
- **"loop_gate.py hook is run by the app"**, "the Agent hook is run by the app": never run a hook by hand.
  `loop_gate.py check` judges a command.
