# Preflight: [project]
- Production repo: [owner/name] · Default branch: [main]
- Project branch: project/[slug] · Status checks required on it: [yes]
- Install: `[command]` · Unit tests: `[command]` · Integration tests: `[command or none]`
- Lint / format / type check: `[commands]` · Rule tests: `[command]`
- End-to-end tests: `[command or none]`
  Optional: the command that runs the whole system the way a person would. Each milestone ends with an item that
  runs it (`idea-to-pr` step 7). `none` is an answer only when the project has nothing that runs. Leave the line out
  when no milestone needs it.
- CI: [workflow names] · Runs on pull requests into: [main, project/**]
- Outside programs: [name minimum-version, one entry per program, entries separated by `;` or `,`, e.g. `python 3.9; git 2.30; gh`]
- Keys and accounts: [names only, never values]
- Guardrails: [repo | agent | none] · Policies: [ids] · Packs: [ids | none] · Dependency allowlist: [in place | not used]
  `Packs:` is optional: the guard-scan packs the person confirmed at intake, ids from `guardrails/packs.json`, comma-separated,
  or `none`. The driver scans only those. Leave it out for every pack. An id not in the index is refused. Not a Chock
  policy: `Policies:` stays Chock's and is checked against `chock.lock`. The hook's own refusals (the "prevent" list,
  `guardrails/prevent.json`) always run and are never listed here.
- Git hooks: [installed]
- Agent tool: [name and version] · Commands allowed without a prompt: `git add`, `git commit`, `git checkout` or `git switch`, `git fetch`, `git push`, `git rev-parse`, [and the project's own prefixes, comma-separated]
- Command prefix format: a program name and plain words of letters, digits, - _ . / (`python -m unittest`);
  never a tool name, a pattern, `*` or a wrapped `Bash(...)` form: the plain prefix is the only form accepted
  here, and the driver builds the tool rule from it itself. The driver also allows the loop's own scripts and
  `git -C`; list no bare `python` for them. Write each prefix as the session will run it (the skills write
  `python`). Delete this line when you fill the file in.
- Budget: per item [80] agent runs · project [n] sessions · [n or none] tokens · [n or none] hours
- Per session: [n or none] turns · [n or none] usd
  The driver passes these to each headless session as its turn and cost caps and never raises one.
- Time limit per item: [n] hours
- Stop after: [3] items failed or parked in a row
- Stall after: [20] minutes
  Optional: a positive whole number, or none. The driver ends a session whose transcripts and run log have not
  grown for this long, and the item fails as stalled. Leave the line out for 20.
- Permissions: [auto]
  Optional: `auto` (recommended) or `strict` (experimental). Auto starts each item session with
  `--permission-mode auto`; the allow rules and the gate are the same in both. Strict starts it with
  `--permission-mode dontAsk`: a call no allow rule covers is denied, but the rules add to your own Claude Code
  permissions. Its list does not yet carry an item session to completion (live dry run 8 denied 16 calls an item
  needed). Any other value is refused. Leave the line out for auto.
- Session environment: [none]
  Optional: variable names, separated by commas, that an item session may see beyond the fixed list in
  `scripts/session_env.json` (PATH, HOME, locale, proxy, CA, git and ssh names, `ENGINEERING_LOOP_HOME`, and the login
  names of your agent). Every other variable of the shell that started the driver (tokens, cloud credentials) is
  withheld. Name here a login variable your agent needs that the list lacks. Names only, never values. Leave the line
  out for none. A python project also gets its own venv, which preflight makes under `<loop home>/venvs` (never in
  the repo): its program folder is first on PATH and `VIRTUAL_ENV` names it. Other languages (Java, Node, Go, .NET)
  are named "not provisioned" with the no-admin fix; the table is `scripts/toolchains.json`.
- Guard scan: [report]
  Optional: `report`, `enforce` or `off`. The driver scans every commit of an item before it merges the item. Report
  records the findings and refuses nothing. Enforce parks the item on a blocking finding, on a file or submodule the
  scan did not read, and whenever the scan did not run. Off runs no scan and the records say so. Any other value is
  refused. Leave the line out for report. Not the same line as `Guardrails:`.
- Guard scan required: [no]
  Optional: `yes` or `no`. It decides only what report does when the scan did not run (a timeout, a missing script,
  an error, more commits than the driver scans one by one): yes parks the item, no merges it and the records say
  `guard scan: not run`. Enforce always parks then. Not allowed with `Guard scan: off`.
- Feasibility tests done at intake: [what, result, date]
