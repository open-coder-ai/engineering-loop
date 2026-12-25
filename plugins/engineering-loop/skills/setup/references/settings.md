# Setup: step 3, the settings file

Part of `engineering-loop:setup`.

Read the production repo (manifests, lockfiles, CI workflows, Dockerfiles, test folders) and write the settings
file, at the path `loop_paths.py show` printed, from `templates/config.md` in the rules skill: install, unit,
integration, end-to-end, lint and type-check commands, local run command, CI workflows. **Run each command once**
and record only commands that work.
- **Complete file.** Write every line of the template, in its order, none left out; the template is `templates/config.md`, or
  `python [plugin scripts path]/check_settings.py template` prints it when the plugin's folder is not readable here.
  When the file is written, run `python [plugin scripts path]/check_settings.py check`, and fix each line it
  names until it passes: the first run reads the same file.
- **Production repo:** the "production key" line `loop_paths.py show` printed, exactly. The project folder is
  claimed by the first repo that adds a feature in it; another repo with the same name is then refused it.
- **Commit subjects:** write `conventional` for a new settings file; write `own` only when the person says the project has its
  own subject rule. An existing settings file keeps what it says.
- **Models:** written by `onboard.py run` (Never assumed, in `SKILL.md`) as
  `explore [x] · write [y] · review [z] · lead [w]`. The line is the person's to edit; a
  run reads it before it asks again (`models.md`).
- **Independent check:** write `on signals`; `always` only when the person asks. A settings file without the line
  is complete and means `on signals`: a second agent reads every change that is more than documents and new tests.
- **Sensitive paths:** offer once: ask which folders or files are sensitive (sign-in, permissions, payments,
  secrets, anything they name) and write their globs; any change there, a deletion included, then gets the
  security pack and the security reviewer agent. With `--no-questions`, or no answer, write "none".

**Committed agent settings.** `claude -p` asks nobody about a repository's own hooks, permissions, env or MCP servers,
so preflight and runs stop and list them until a person allows that exact content (`preflight_accept.py
accept-settings`, printed by the stop; you never run it). `disableAllHooks` is never accepted. Instruction files stop
nothing. What a called script calls in turn is not covered.
