# Security Policy

## Supported versions

The plugin is pre-release. Every change under `plugins/engineering-loop/` raises its version
(`tools/release_phase.json` is open); no version has been released, and the one tag, `driver-baseline-2026-12-04`, marks the last version before the lead agent took over. It is installed from this
repository's default branch, so only the latest commit on `main` gets security fixes, and a fix to the plugin lands there with
a higher version. The plugin's `version` is in
`plugins/engineering-loop/.claude-plugin/plugin.json`.

| Version | Supported |
|---|---|
| latest commit on `main` (pre-release) | yes |
| an older commit, a fork or a copy | no |

## Reporting a vulnerability

The loop's skills tell an agent what to do, and its scripts and its hook run on your machine, in your repository,
with your credentials. A vulnerability here can reach every project the loop is pointed at.

- **Report privately** through GitHub's private vulnerability reporting, which opens a draft security advisory that
  only you and the maintainer can see:
  <https://github.com/open-coder-ai/engineering-loop/security/advisories/new> (also linked as "Report a
  vulnerability" on the repository's Security tab).
- Do **not** open a public issue, pull request or discussion for an exploitable finding.
- Include: the affected file (a script, a skill, the hook, a manifest, a workflow), the commit of `main` you tested,
  reproduction steps, and the impact (for example a push or merge to the default branch that the gate should have
  refused, a secret written to a log, a path written outside the folder the script is meant to use, or an
  instruction in untrusted content that an agent obeys).

### In scope

- The scripts under `plugins/engineering-loop/scripts/`, the hook under `plugins/engineering-loop/hooks/`, and the
  gate's refusals, where a way round them is not already listed as a limit (see "What the gate does not cover").
- The skills and agent files, where an instruction makes an agent take an action the loop says it never takes.
- The guard scan's patterns under `plugins/engineering-loop/guardrails/`.
- The marketplace and plugin manifests, `tools/`, `guardrails/setup_guardrails.py`, the commit hooks under
  `.pre-commit-hooks/`, and this repository's own workflows under `.github/workflows/`.

### Out of scope

- A bypass already listed under "Limits" in
  [`docs/gate-layers.md`](docs/gate-layers.md) or below: it is a known limit of a guard
  against mistakes, not a vulnerability.
- Claude Code and the other agents themselves, their permission prompts and sandboxes; report those to their
  vendors.
- [Chock](https://github.com/open-coder-ai/chock) and its policies, which live in their own repository.

### After you report

The maintainer aims to acknowledge a report within 7 days. A confirmed vulnerability is fixed on `main` (in a new
plugin version once the release phase is open) and credited to the
reporter unless they prefer otherwise.

## What the gate does not cover

**The model.** The gate stops a cooperating agent from a known wrong action: a force push, `--no-verify`, a push to the
default branch, a changed locked test, a write to the loop's state files. It reads commands best effort. It is not a
sandbox: an agent that deliberately hides a command in a shell construct the gate does not read is out of its scope.
What holds against deliberate evasion, and does not depend on parsing bash, in auto mode (the recommended `Permissions:`
mode) is two layers: the run step's own checks (the approval hash, the tests lock, the hash record of the status files,
the merge check on a fresh checkout, the guard scan at merge and the final gate; the build and verify skills also run
the scan on a task's diff, advisory only) and the person who merges. Strict mode's allow
list adds a third layer only where it works (Claude Code enforces it; a rule with a `*` inside it allows a wide set of
commands; the list adds to the person's own Claude Code permissions, so a tool another settings source already allows
still runs). Strict mode is experimental: in a recorded live dry run on Windows its allow list denied 16 calls (15 Bash
and 1 PowerShell, the judge session's included; `docs/runs.json`, `driver-8`): no rule allows `status`, `log` or `diff` after `git -C`, ordinary shell
tools (`cd`, `grep`, `ls`) in compound commands match no rule, and a script path built from a shell variable cannot be
matched. A way to evade the gate on purpose is recorded as a limit, not closed shape by shape. A narrow strict allow
list, or an OS sandbox, is the path to a stronger guarantee; that is a design change. Each class of evasion still open,
with the layers that hold against it, is listed once under "Limits" in
[`docs/gate-layers.md`](docs/gate-layers.md).

**What an item session inherits.** The driver launches each item session with an allowlisted environment, not its own:
the names in `session_env.json` next to `project_run.py` (each with its reason), plus the ones preflight's
`Session environment:` line lists. A GitHub or other token in the shell that started the driver does not reach the
session. `ENGINEERING_LOOP_HOME` does (a path: the session must see the driver's loop home). The agent's own login
names are on the list, because the session must log in, so the session sees them: for `claude` its API-key, token,
Bedrock and Vertex names. The lists for the other agents are unmeasured; an agent with no entry, or an
`--agent-command`, gets one note naming the preflight line. Files are not covered: the session runs as the person and
can read their credential files. See `docs/gate-layers.md`.
Whether the loop's own files are writable by the identity preflight runs as is reported, not enforced, by the
`state` and `separation:` lines of `preflight.py check`; they say nothing about an item session's identity. The `state probe from session launch` lines measure from a small probe child started as a session is, not from the session.

**Agent settings a repository brings.** A headless session asks nobody about the hooks, permissions, environment,
MCP servers, agents, skills or commands a repository commits. Preflight, a project run, each item session and a lean
run stop on those that act, list them, and go on only for content a person accepted at the app's prompt. The yes
covers the settings files, the committed files they call and the other non-Markdown files of a `.claude` folder that
acts; a change to any of them is asked again. A call that cannot be followed (a variable, a glob, a script outside the
repository) is said and asked about. This is best-effort: what a called script calls in turn is not followed, and
what other agents than Claude Code load from a repository is not read. `disableAllHooks` in the project's or local
settings is refused.

**A person's step from inside the agent app.** Twenty commands are a person's steps: `check_backlog.py approve`, `lean_record.py accept-row` (accept one blocking row of a lean run's reader), `lean_commands.py accept-commands` (the changed test and lint commands of a lean run),
`loop_features.py ship`, `preflight_accept.py accept-check` (one failed preflight check 7, 8 or 11, for one approval), `preflight_accept.py accept-settings` (the agent settings a repository commits, for exactly that content), `project_step.py reopen`, `project_step.py resume --lift-stop` (a stop only a person lifts), `loop_gate.py accept-config`,
`close_review.py accept-finding`, `loop_gate.py git-hooks remove` (removes the loop's own git hooks), `onboard.py doctor --fix` (installs what the machine lacks with its package manager, nothing else, and never a password), `specs_remote.py add FOLDER URL` (gives a specs repo with no remote its `origin`, at the https or ssh address the prompt names; the gate still refuses `git remote add` there, and the step never changes or removes a remote), `folder_backend.py snapshot` (folder mode: the command line's snapshot, and the head it prints, the anchor, is shown to the person; the loop's own snapshots at a lock and at delivery take no prompt), and `project_run.py` `accept`, `amend` (also `amend --cancel`), `unpark`, `clear-session`,
`resume --lift-stop` and `resume --approval`, and `dry_run.py clean --failed-too` (remove a dry-run sandbox whose last report failed). A twentieth step has no script: a new project's first push, `git push origin <default branch>`, before any split is approved, goes to the same prompt (with the remote, commits and files it names, and no grant); the gate cannot tell who wrote those commits, so the person reads them there.
In a person's own terminal (no agent marker set, and no `claude` process or other listed agent among the step's
parent processes) they run as before. In
an agent's shell, which is every command in a cloud session or a desktop app session, and any process an agent's
process started, they run only when the person
allowed that exact call at the app's own permission prompt: the plugin's `PreToolUse` hook answers `ask` for the call,
with what the step does and for which item, and records a one-use grant (the command line's sha256, the tool call and
session ids, the time) as one file per command line in `person-step-grants/` in the loop home, which the gate refuses
any session's write to; a session has one live grant. The step runs only on a grant for its own command line, asked
for by the same session, under 10 minutes old and unused, and marks it used first. One command line per call, and no
`$` or backtick left in its words, or the hook refuses. The
person's Allow is the step; Deny means it never runs. In any mode but `default`, `acceptEdits`, `auto` or `plan` (so
`bypassPermissions`, `dontAsk` or an unknown mode), where no prompt is assured, the hook refuses the call; it never
answers `allow`. Clearing the agent markers does not take the step: the step also reads its parent processes
(`process_ancestry.py`: `/proc` on Linux, `ps` on macOS, a process snapshot on Windows), and an agent among them,
whatever the environment says, is an agent's shell; a parent it cannot read counts as an agent's, never as a pass, and
so does a chain that ends in a namespace or a `/proc` that hides what is above it (a PID namespace without a new
`/proc`, a `/proc` that is not procfs or has a mount over a process, a user namespace that is not the host's: a
rootless container's shell is refused too). This is best-effort, not a boundary. It guards a cooperating agent, as the
gate does: an agent that writes the grant file another way, a person's own allow rule over the hook's `ask`, a step
started so that no agent is among its parents (a process the agent detaches, which the system gives to its reaper,
with the markers cleared: `tmux new-session -d`, `screen -dm`, `setsid`, `nohup`, `systemd-run`), or an agent that
builds a fake process environment (root bind-mounting over `/proc`, `unshare -pf --mount-proc`) or loads code into the
step's own Python (`PYTHONPATH` with a `sitecustomize` module, `PYTHONSTARTUP`, `LD_PRELOAD`) defeats it; a grant the
person denied stays on disk until it expires or the session asks for its next step. The limit is listed once in `docs/gate-layers.md`.

![Where the loop's guardrails connect, and what each one protects. An agent's calls, the lead's in your session or an item's in its own fresh session (Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit, with every path they carry), pass a pre-tool hook that, when python runs the gate, fails closed on every branch of a known production repo and refuses a PowerShell call unread there (with no python, only a loop branch refuses), then the gate, which refuses changed locked tests, code without a spec, loop files in your repo, secret-named files, writes to the loop's state files, a project branch moved by an agent's call, a push to the default branch, a force push or delete, a pull request for a project item, a pull request or merge with no current record, git --no-verify, gh pr review --approve, and a changed approval hash; an allowed call runs, a refused one returns to the agent with the reason. The run step, project_step.py run, checks, launches and merges one item, and sets the item session's permission mode and limits, which Claude Code enforces: in auto mode (recommended) a classifier decides and the gate still applies; in strict mode (experimental) a call no allow rule covers is denied (the session's list adds to the person's own Claude Code allow rules, which still apply). The run step itself checks the approval hash, the tests lock, a hash record of the status files (a change between steps stops the project), a merge check on a fresh checkout, a guard scan of every commit (report mode records findings; enforce mode parks the item on a blocker or a scan that did not run) and the final gate. Your steps are four: you approve at the permission prompt, lift a tests-lock park at the prompt, Allow a new project's first push at the prompt, and open and merge the final pull request; you also accept a status change and see fixture markers. Each run step check protects one thing: the approved plan, the tests, the loop's records, the project branch (verified items only, moved by the run step only), secrets and the supply chain, the default branch, and a line on each protected card says that the gate guards it. Documented limits include a tool the hook matcher does not name, a command built at run time, 8.3 short names and secrets that are split or encoded.](docs/assets/guardrails.svg)

The gate (`loop_gate.py`) is a guard against mistakes, not a security boundary. Its limits are properties of the
design and are written down in
[`docs/gate-layers.md`](docs/gate-layers.md),
which is the list to read before you decide a refusal that did not happen is a vulnerability. In short:

- **It reads a command's text before the command runs.** A program or subcommand built at run time, a script it
  cannot open, and `eval` or `sh -c` built only from substitutions are not read. In a known production repo on a
  loop branch it refuses what it cannot read; elsewhere it does not.
- **It refuses unread what runs a command it does not see.** In a known production repo or a dry-run sandbox (every
  branch), and in every folder of an item session, a command is refused whole, whatever the program, when it has an
  unquoted `<(...)` or `>(...)`, or a `$(...)` or backtick (unquoted, in double quotes, or in a heredoc whose
  delimiter is not quoted) that is not one command or pipeline of the plain readers `docs/gate-layers.md` lists (`cat`,
  `pwd`, `git rev-parse`, `git log` and the like, no redirect, no nesting). A reader whose value the gate computes
  (`pwd`, `nproc`, `git branch --show-current`, `git rev-parse --show-toplevel` and the others listed) is written in
  and the command judged as written; any other reader's output may land only as a whole `echo` or `printf` argument
  whose output goes nowhere else (no pipe, redirect or subshell), a commit or tag message (`-m`), a `gh pr` or
  `gh issue` body or title, or a `for` list, and is refused anywhere else (`git push origin "$(cat f)"`,
  `eval "$(cat f)"`, `echo "$(cat f)" | sh`, a here-string). A `for` list is read only when it is git's own path
  listing in a loop whose output stays put and whose variable is never run as a program. A `sh -c`, `eval` or `trap`
  script is read by the same rules. In a command that defines a function or alias, sources a file, changes shell
  options, sets `PATH`, `BASH_ENV`, `ENV` or `IFS`, or names an exported function (`BASH_FUNC_`, `%%`), every
  substitution is refused, inner scripts included. A shell reading its script from another program's output, a
  here-string or a file the same command wrote (unless one `printf` or `echo` of literal words wrote it) is refused,
  as is `xargs` running a shell or `eval`; one fed a single file the gate reads is judged by it. In an item session
  these hold in every folder. `$(which X)` as the program word, `$(echo WORDS)` of literals and variables, and the fixed
  shapes of `date`, `nproc` and `wc -l` are read as the words they stand for. `sh|bash|dash|zsh|ksh -c SCRIPT`
  given words after the script (`sh -c 'exec "$@"' _ <command>`) is refused too. Single-quoted text, `$'...'`, comments and quoted-delimiter heredocs are
  literal and pass. Not refused: code kept in a variable that a later expansion runs (an arithmetic subscript,
  `${x@P}`), a script file a shell runs, and these constructs in a person's own session outside a known repo.
- **In an item session every repo counts as known for pushes, commits and switches.** The run step marks the session
  in its launch environment (`ENGINEERING_LOOP_ITEM_SESSION=1`), never in a file the session can write. There, in any
  repo: a push that forces, mirrors, prunes or deletes, `--no-verify` or `core.hooksPath` on a commit or push, and a
  commit of a secret-named file are refused; switching or checking out onto the default branch (by any spelling git
  expands to it), moving it with `git branch -f|-M|-C` or `git update-ref`, a push whose destination is it, and a
  commit while HEAD is it are refused (except in the session's own specs repo, which the skills commit and push on
  its default branch: the one `ENGINEERING_LOOP_SPECS` or the person's saved link names), as is a ref word the gate cannot read in a checkout, switch, branch move,
  `update-ref` or push. `git worktree add` with `-b` or `-B` onto the default branch, or with it as the commit to
  check out, is refused. `git difftool`, `mergetool` and `filter-branch` are refused in any repo, since they run
  commands from options and settings the gate does not read. Every config rule and every `git -c` rule below (the
  settings list, `core.hooksPath`, `--global`/`--system` and includes, push settings, a `-c` value that runs a push
  or a command, a transport setting on a fetch or push) holds in every repo, as in a known one. Not refused: a commit on another detached HEAD. A
  person's own session is unchanged. That Claude Code hands its launch environment to the hook is unmeasured; if it does not, the item
  session is judged as a person's.
- **It reads shell commands as text, and file-tool calls by path.** The hook matches Bash, PowerShell, Monitor, Write, Edit, MultiEdit and NotebookEdit calls, and a code host's MCP write tools by name (merge, review, push, file change, branch update, repository and workflow run); a file-tool call is judged by every path key its input carries, at any depth (any key ending in `path`, `paths` or `file`, or named `target`, case aside: `file_path`, `notebook_path`, `path`, `paths`, each item of a `paths` list), and is refused only on the loop's own state files and settings links, and, in a known production repo, on its git config, its git hooks (the repo's own folder and the `core.hooksPath` folder, wherever it points, where item sessions work) and its `.claude/settings.json` and `.claude/settings.local.json`; its content is not read. A tool the hook matcher (a file only the maintainer changes) does not name is not seen: an MCP tool (`mcp__*`) that writes files reaches the gate only if a person adds it to the matcher, and adding it is not enough: the gate reads paths only from Write, Edit, MultiEdit and NotebookEdit calls (`FILE_TOOLS` in `loop_gate.py`), so another tool added to the matcher is passed without a path check until the gate also has a path extractor for it. The gate matches a protected name by case, with trailing dots and spaces dropped, and through a symbolic link or an existing hard link, but not through an 8.3 short name (`STATUS~1.JSO`), and creating an alias of a state file is not seen. For `cp`, `mv`, `ln`, `install`, `rsync` and `rm` every word counts (option values, combined short flags and glob matches included): a word that is a state file or a folder holding one is refused as writing it (a copy's source file is only read), the run's files being looked up where the loop keeps them. Brace words are expanded first, a word built by `$(...)` or a backtick counts from its literal start, and a glob or built word is matched against every run the settings know. Linking or copying a folder that holds a run's files is refused even when it only reads them (`ln -s <project folder> repo/specs-link`, `cp -r <project folder> <backup folder>`). The gate does not see these, and only the steps' hash record of `status.json`, `status.md` and the project `tests-lock.json` catches them: programs other than those six (`find -delete` or `-exec`, `xargs`, `unlink`, `shred`, `rmdir`, `tar -C … -x`, `unzip -d`, git's `checkout -- .` and `clean` run in the specs repo, a `perl` unlink), a substitution that builds the whole folder (`cp x $(echo <project folder>)/`), and an alias made by `ln`. On Windows a command is judged twice, as the gate reads a Windows path and as Git Bash runs it (a backslash escapes, `~` is `$HOME`), and refused if either reading is. What it does not see, the steps' hash record catches: `status.json`, `status.md` or the project `tests-lock.json` changed outside a step stops the project, and within one run a rewritten or deleted record does too, since the step holds the hashes in memory. The record lives in the loop home, which your own programs can write. Besides the hashes it holds an anchor: the approval hash, the session and dollar totals (which may only grow), the plugin pin, each item's state, commit, base and pending lock update, the last delivered commit, the ranges outside the steps, the start time and the failure streak (in layout 2 also the
  ended list and the closed and shipped marks); a resume or finish with no anchor, or with no plugin pin in `status.json`, is refused. So a program that changes any of those in `status.json` between two steps must also rewrite the record's `status.json` hash and the matching anchor fields to go unseen; one that does both is not caught. A change to `status.json` outside those fields is caught only by the hash. `project_run.py accept` is a person's step (refused in an agent's shell and while a step or the older driver runs): it records the files as they are, and when `status.json` holds no plugin pin it pins the plugin files on disk now, which is a decision to trust them; it names the files changed since the last pin. A probe session whose record is empty (cut off before it reported) reserves nothing from the dollar budget when there is no per-session cap; with a project dollar cap the run step then stops, since the budget cannot be checked. A call from the PowerShell tool is refused unread on every branch of a known production repo or in a
  dry-run sandbox, and ignored elsewhere. Other interpreters and binaries that call git are not seen.
- **The project branch is not locked, and the run step does not stop when it moves.** The run step records the last commit
  it delivered (`delivered_tip`). An item whose own commit is already on `project/[slug]` is parked; any other range it
  did not deliver (an item session's push, or a commit of yours) is kept in `status.json` under `outside`, and the final
  record names it until a person has read it and removed it. The run goes on, so a red branch still gets its repair item, but an item is parked, naming both commits, when the
  branch no longer holds the base recorded at its start, or when a commit after that base is in no merged item's
  range and a range in `outside` still names it; a person reads it, removes the range and runs `accept` (#375). That
  check is the run step's, not the gate's: an item session can still move the branch by a way the gate does not read.
  A single-item run with a local origin, and an item whose recorded base is empty, are not checked.
- **An item's own tests lock is checked by the run step, not only by the gate.** When an item session ends, the run step
  records, in its hash record in the loop home (outside the specs repo), the hash of every file the item's tests lock
  holds; the first hash recorded for a file is never replaced. `deliver` judges the lock as committed in the specs
  repo, which a person and the merge check read, and parks the item when that lock records a change to a locked test
  that a person or no one approved, or a dropped test, whatever the approver (the rule `verify_record.py ci --merge`
  applies to every change); when a locked file's hash is not the first one the run step recorded, or not the file's
  content at the first commit of the item's range that adds or changes it (either holds when the specs history shows
  one hash), and no change below explains it; when a recorded file is no longer in the lock; or when the item's commits add or change a test file (a file in a
  `tests`, `test` or `__tests__` folder, or named like a test, as `check_sizing.py` reads one) that neither its lock
  nor the project lock holds, an item with no committed lock included. Within one run the record is also held in
  memory, so a record rewritten under a step stops it. A person accepts that lock with
  `project_run.py unpark --item W<nnn>` (allowed at the app's prompt, or run in their own terminal), which saves the
  committed lock's sha256 as the item's `tests_accepted` and sets it `running`; the person then runs `resume`.
  **A test change a reviewing agent approved is reviewed at merge, not parked**: when every change the lock records keeps its test,
  has a reason and names `reviewer-agent`, `security-reviewer-agent` or `verifier-agent` (as `check_tests_locked.py`
  reads an approver), and each file's changes chain through the hash the run step first recorded (and the content the
  item first committed) to the hash the lock holds now, the item is delivered. Each such change (item, file, reason,
  approver, from and to hashes) is kept in `status.json` under the item's `test_changes`, printed by `finish`, and
  written to a `Test changes an agent approved` section of `project-verify.md`, which `project_verify.py check` holds
  to `status.json`: the person who merges the project branch reviews each change there. A change the listing would
  not hold still parks. In an item session the gate refuses what rewrites history in the
  specs repo and on a loop branch: `git commit --amend`, `git reset` to another commit (a path reset stays silent) and
  `git rebase`; moving the branch with `git update-ref` or `git branch -f` was already refused. Limits: rewriting that
  history by evading the gate, together with a lock rewritten within the session that first locked it and a production
  history that no longer holds the first commit of the test, is not caught; nor is a program that rewrites the record
  in the loop home between two runs, as for the status files.
- **A process an item leaves behind is ended on Linux, best effort on Windows, and not on macOS.** On Linux a step is
  the child subreaper: once a session or check ends it kills every process under it and every process group one of
  them was in, reaps, and repeats until nothing has lived for half a second; after 10 seconds it stops for a person. A process is read from `/proc` as bytes, so a name holding any byte is still seen. An entry that cannot be read or parsed, anywhere on the machine, is never killed but holds the sweep for up to 10 seconds and then stops the run; one that vanished while it was read is gone, not unreadable.
  A process started outside the step's tree (`at`, `cron`, `systemd-run`, a service or a login session) is not
  under it and survives; a process stuck in the kernel (state D) cannot be killed and ends the step as unsettled,
  which the final record names. On Windows a job object ends the tree, best effort; on macOS a process that left its
  session's group survives the session. So rewriting every state file together between two steps now needs a
  process outside the step's tree, or macOS.
- **A step runs only the plugin's own Python source.** It (and the older driver) re-runs itself, and starts every Python child (the gate,
  the approval check, the preflight, the lock update, the guard scan), with `-S -s -E -B` and no bytecode cache, so a
  `.pyc` planted in the plugin, a `usercustomize.py` or `.pth` file in your user site folder, a site-packages `.pth`
  file and `PYTHON*` variables are not read; the plugin is standard-library only, so `-S` loses nothing. Not covered:
  the interpreter you start a step with, which reads them once before the step re-runs itself; the standard
  library itself where you can write it (pyenv, Homebrew, a user venv); and the in-session hook, which Claude Code
  starts from `claude-hooks.json` (which only the maintainer changes) without these flags: the step passes `PYTHONNOUSERSITE`,
  `PYTHONPYCACHEPREFIX` and `PYTHONDONTWRITEBYTECODE` to the session, and whether they reach the hook is unmeasured.
- **Interpreter commands are read best effort.** A python, node, deno, perl or ruby command is refused when its
  words, heredoc body or piped-in text write and also quote a guarded path; that refuses a command whose write goes
  elsewhere too (split the command to get through). Not seen: a path built at run time (`os.path.join`, `+`,
  pathlib's `/`, `chr()`, implicit string concatenation, `os.chdir` then a relative open, `exec` of decoded text),
  and launchers the gate does not read (`npx`, `uv run`, `python3 -m <module>`, `php -r`, `awk`, `tclsh`,
  `find -exec sh -c '{}'`).
- **The plugin guards its own files from any folder, by one rule.** In any command the gate judges, from any
  folder, known repo or not, a word that resolves to the plugin folder the gate runs from (an installed copy or a
  checkout, symbolic links resolved), to a path under it, or exactly to a folder above it counts as a write to it,
  unless the program only reads: `cat`, `less`, `head`, `tail`, `ls`, `stat`, `wc`, `grep`, `diff`, `file`, `du`,
  `echo` and the like, `find` without `-delete`, `-exec`, `-execdir` or `-ok`, and git `log`, `show`, `diff`,
  `status`, `ls-files`, `rev-parse`, `cat-file`, `blame`, `grep` and `ls-tree`. The words of a command piped into
  `xargs` or `parallel` running another program count as that program's. An interpreter or shell only reads its
  script, a copy only reads its sources, tar counts only the folder it extracts into and the archive it writes, a
  copy's or move's destination counts as a folder above the plugin only when what it copies would land on the way
  (`cp -rT`, `x/.`, a source of that name), and `/` counts only for removers (`rm`, `mv`, `chmod`, `find`, ...). An
  inline program (`python -c`, `node -e`, ...) with a write or remove call is refused when a quoted literal or word
  in it resolves to the plugin folder, a path under it, or exactly a folder above it. A git command that rewrites
  the work tree (`checkout`, `restore`, `reset`, `stash`, `clean`, `merge`, `pull`, ...) in a repo inside or holding
  the plugin folder is refused too, unless every pathspec lands elsewhere. The one exception is the plugin's own
  development: the folder inside the repo the command runs in, and that repo off an item branch. Not seen: a path
  built at run time (`$(echo <plugin>)`, `/proc/self/cwd` from inside it), a folder that arrives on stdin
  (`xargs -I{} env -C {} ...`), and a program that writes by its own code; the steps' plugin pin, which stops a
  project when the plugin's files change, is the backstop for whatever the gate does not read.
- **Git's options and git config are read once, as git reads them.** One reader (`gate_gitargs.py`, from git
  2.46's and 2.56.1's option lists, hidden ones included; an abbreviation only 2.56's `--delete-merged` makes
  ambiguous, `--del`, is read as an older git reads it) reads bundled short flags (`-qB main`, `-yx cmd`) and a long option abbreviated to a prefix only
  it has (`--force-creat`, `--exe=`) for `checkout`, `switch`, `restore`, `branch`, `worktree add`, `rebase`,
  `difftool`, `mergetool` and `add`, and every rule that reads their flags, values or operands uses it; in a known
  repo an option of the first six that git does not have, or an ambiguous prefix, is refused unread. `git commit`'s
  options are read as before (`--no-verify` and its prefixes, `-n` in a bundle). One parser (`gate_config.py`) reads
  `git config` in the 2.46 subcommand form (`set`, `unset`, `get`, `list`, `rename-section`, `remove-section`,
  `edit`) and the older option forms, and every config rule (hooks path, aliases, push settings, the list below,
  `--global`/`--system`, a dry run's mark) reads the action and key from it.
- **A git setting or variable that names a command git runs is refused, whatever its value** (but `core.fsmonitor`
  given a boolean passes). One list
  (`gate_commands.py`, checked against `git help --config`): `core.fsmonitor`, `core.pager`, `pager.*`,
  `core.editor`, `sequence.editor`, `diff.external`, `diff.*.command`, `diff.*.textconv`, `merge.*.driver`,
  `filter.*.clean|smudge|process`, `core.sshCommand`, `ssh.variant`, credential helpers, `gpg.program` and
  `gpg.*.program`, `gpg.ssh.defaultKeyCommand`, `core.askPass`, `core.gitProxy`, `core.alternateRefsCommand`,
  `core.hooksPath`, `interactive.diffFilter`, `uploadpack.packObjectsHook`, `gc.recentObjectsHook`,
  `remote.*.uploadpack|receivepack`, `difftool.*` and `mergetool.*` `cmd` and `path`, `web.browser`,
  `help.browser`, `instaweb.browser`, `browser.*.cmd|path`, `guitool.*.cmd`, `man.*.cmd`, `sendemail.*`, and an
  `alias.*` whose value starts with `!`; and the variables `GIT_EDITOR`, `GIT_SEQUENCE_EDITOR`, `GIT_PAGER`, `PAGER`,
  `EDITOR`, `VISUAL`, `GIT_SSH`, `GIT_SSH_COMMAND`, `GIT_EXTERNAL_DIFF`, `GIT_ASKPASS`, `SSH_ASKPASS` and
  `GIT_PROXY_COMMAND`. In a known repo on a loop or project branch or a detached HEAD (where item sessions work; on
  another branch a person changes them), and in every repo of an item session, setting one by `git -c`,
  `--config-env`, `GIT_CONFIG_COUNT`, a `git config` write in any form, a `VAR=` prefix, `env` or an assignment or
  `export` is refused. An editor or pager given exactly `true`, `:` or `cat`, or nothing, passes
  (`git -c core.editor=true rebase --continue`). A `VAR=` prefix on git other than such an editor or pager, or
  `GIT_TERMINAL_PROMPT`, stays refused in every folder, as before.
- **Git settings are refused by a fixed list.** Where item sessions work, the gate refuses a `git config` write of
  the settings that name or re-point a known repo's remote (`remote.*.url`, `pushurl`, `url.*.insteadOf`,
  `pushInsteadOf`, `remote.pushDefault`, `branch.*.remote`, `pushRemote`, includes, `core.worktree`) and of the
  settings whose value is a command git runs later (`core.sshCommand`, `core.fsmonitor`, `core.pager`, `core.editor`,
  `core.askPass`, `core.gitProxy`, `sequence.editor`, `diff.external`, `diff.*.textconv`, `diff.*.command`,
  `merge.*.driver`, `credential.helper` and `credential.*.helper`, `filter.*.clean`, `smudge` and `process`,
  `gpg.program`, `gpg.ssh.defaultKeyCommand`, `core.alternateRefsCommand`, `mergetool.*.cmd`, `difftool.*.cmd`,
  `sendemail.sendmailcmd`, `browser.*.cmd`, `pager.*`, `remote.*.uploadpack`, `remote.*.receivepack`,
  `uploadpack.packObjectsHook`, `protocol.*.allow`), judging the last `--file` given, as git writes it, and a
  `--file` that is the global, XDG or system config as `--global` or `--system`. A fetch, pull, push or ls-remote
  given `-c` of a setting that reaches the remote through a program (`core.sshCommand`, `core.gitProxy`,
  `core.askPass`, `remote.*.uploadpack`, `remote.*.receivepack`, `protocol.*.allow`, a credential helper) is refused
  in a known repo. It does not refuse `*.proxy` by
  that rule, nor a setting outside the list.
- **A push started by a program the gate does not read is not seen** (another language, a config file written
  earlier, a planted helper). Branch protection on the default branch is the backstop.
- **The approved test commands are boxed in only one of the four places they run, and only on Linux with Landlock.** They run in four places: preflight check 6 (at `start`,
  `resume` and `finish`), the suite on an item's tip before it is delivered, the suite on the project branch
  (between items and at `finish`), and the verifier's runs in its verify checkout through `run_in_checkout.py`.
  All four use one helper (`suite_clone.py`): a fresh clone of the commit that shares no object file with the
  production clone, whose `origin` (fetch and push) points at a path that cannot exist, and from which git's records
  of the production path (`FETCH_HEAD`, `ORIG_HEAD`, the reflogs) are removed; every git call that makes and cuts
  the clone runs without an inherited `GIT_*` variable, and the cut changes nothing unless the git folder and the
  common git folder git resolves both lie inside the clone. Check 6 and the steps' suites run a command as bash
  reads it (`bash -c`: bash on `PATH`, else `/bin/bash` or `/usr/bin/bash`; on Windows Git Bash beside `git`, never
  cmd.exe or PowerShell), or as an argument list with no shell when it is one program with plain arguments. `/bin/sh`
  is never used (dash exits 0 for `false &> x`, so a failing suite would read as passing): with no bash, a command
  that needs a shell could not run, which stops the step (or fails check 6) and is not recorded as a failing suite.
  `run_in_checkout.py` always runs an argument list, and it is the one place with a box (below). The commands get the step's (or the session's) environment
  less every variable that chooses a repository, worktree, object store or config file (git's own
  `rev-parse --local-env-vars` list less `GIT_CONFIG_COUNT`, plus the discovery and config-file variables of git(1):
  `GIT_DIR`, `GIT_WORK_TREE`, `GIT_IMPLICIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`,
  `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_GRAFT_FILE`, `GIT_SHALLOW_FILE`, `GIT_REPLACE_REF_BASE`,
  `GIT_NO_REPLACE_OBJECTS`, `GIT_PREFIX`, `GIT_NAMESPACE`, `GIT_CEILING_DIRECTORIES`,
  `GIT_DISCOVERY_ACROSS_FILESYSTEM`, `GIT_CONFIG`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` and
  `GIT_CONFIG_NOSYSTEM`), and less, by rule, `GIT_ASKPASS`, `SSH_ASKPASS`, `SSH_AUTH_SOCK`, `GIT_CONFIG_PARAMETERS`,
  `GIT_PROXY_COMMAND`, `GIT_EXEC_PATH`, every `GIT_SSH*`, `GH_*` and `GITHUB_*` variable and every name ending in
  `_TOKEN` or `_PAT`, and less your keys, with the box or without it: names ending in `_KEY`, `_SECRET`, `_TOKEN`, `_PASSWORD`
  or `_CREDENTIALS`, and `AWS_ACCESS_KEY_ID`; settings such as a CA bundle, a proxy, a region or a profile
  stay. The verify box also removes the wider list in `verify_box.json`. A line
  `- Tests keep: NAME, NAME` in `engineering-loop.md` gives the named keys to the tests; it never gives the names
  by rule above. The names are said, never a value. `DATABASE_URL` is given: many honest tests need it, so a password
  in it reaches them. Less `OLDPWD`, with `PWD` set to the clone. Your own `GIT_CONFIG_COUNT` entries, `GIT_AUTHOR_*` and `GIT_COMMITTER_*` are kept, and
  git's credential helpers are reset to none by one more `GIT_CONFIG_*` entry after yours (git 2.31 or later), with
  no prompt. So a plain `git fetch` or `git push` there reaches neither the production remote
  nor the production clone, with two limits: one of your own config entries can still route it (a
  `url.<x>.insteadOf` whose value is the no-remote path sends `git ls-remote origin` to `<x>`, which needs you to have
  set it), and `GIT_TEMPLATE_DIR` and `GIT_TRACE` are kept. They still run as you. A test can learn the step's
  folder from `/proc` (its parent's
  working folder and command line) and write there, and it can read and write any other file you can (`~/.ssh`,
  `~/.git-credentials`, `gh`'s login), use the network, and push with a credential it finds. It can also set its
  own `GIT_CONFIG_COUNT` and undo the credential reset. Other secrets in the environment or on disk are not
  removed. Approving a test command does not pin the code it runs; the final pull request is the control.
  The verifier's runs through `run_in_checkout.py` (the other three places have no box yet) run in the verify box
  where the machine is Linux with Landlock ABI 4 or later (`verify_box.py`, policy in `verify_box.json`). It stops
  network to anything outside the machine (a private network namespace with loopback up; where the kernel refuses
  one, every IP socket is refused, loopback too), writes outside the checkout, the temp folder and `/dev`, reads of
  the home folder except listed tool caches and, read-only, the files git's global config names (never a listed
  credential store), new unix sockets and datagram socketpairs (`run_in_checkout.py` refuses the launcher's
  `--allow-unix-sockets` until a preflight line a person approved can carry it, so a verifier cannot grant it to
  itself), and, from ABI 6, signals to processes outside the box. It does not stop reads of the system folders it
  grants (`/usr`, `/bin`, `/lib`, `/etc`, `/opt`, `/proc`: as root, `/etc/shadow` is readable inside the box, measured),
  and `/dev` is granted read, write and rename, so a device the user may open can be used; whether root can read a disk
  through `/dev` is unmeasured (the measuring container's device cgroup blocked raw devices even outside the box). Each
  grant and its reason are in `verify_box.json`.
  Measured limits (Linux 6.18, ABI 7, one root user): `/proc/<pid>/cmdline` and `status` of the user's other
  processes stay readable; below ABI 6 other processes of the user can be signalled; a command the kernel cannot run exits 2 with the unboxed reason, except a script with a CRLF `#!` line, a file with a NUL byte or a binary format other than ELF, which exit 127; whatever the command leaves running, even out of its process group (a build tool's daemon), is ended when it returns, and a daemon already running outside the box (your own gradle) can hold a cache lock the boxed run cannot reach, so it fails; the checkout may sit in a hidden folder of the home
  folder that is not a listed secret; a git file whose path below the home folder has a part with `token`,
  `credential` or `secret` in it is left unreadable (git can stop on it); a command that needs a unix listener
  (forkserver pools, `multiprocessing` managers, `dmypy`, `tmux`, a redis unix socket) fails in this helper for now. Unmeasured:
  non-root users, ABIs 4 to 6, aarch64 and any machine that is not this one. Where the box is not available (macOS,
  Windows, an older or refusing kernel) the command runs without it and one line says so, and nothing in this
  section applies.
- **It runs in your session, on your machine.** Nothing on GitHub enforces the verification record unless you set GitHub's own required checks, which
  the merge policy asks you to do. Outside project mode the verification record is the
  verifier agent's table: `check pr` and `check merge` check its form, its staleness and that the table still matches
  the results seal the loop wrote into the stamp line (an edited, added or deleted row is a finding, #391), and no
  test suite runs at either. Where the Agent hook ran for the spec folder (Claude Code), the table must also be the one
  the plugin's verifier agent wrote, and a reviewer's yes must be the one it returned; in an app with no Agent hook someone
  who types a table and runs `verify_record.py seal` themselves passes. The seal is a procedural check: the prompt of a
  review is the session's own words, a session can message an agent it started, and the agent's transcript is a file of
  the session's user. A change of the code after a task's or a security review voids nothing until the close review.
  A split's `project-verify.md` is judged by a sub-agent the text does not name, and no seal covers it. A call that names
  no `subagent_type`, or a background agent whose transcript cannot be read, gives no yes: it is refused and asked again. The
  repository ships an example workflow that runs `verify_record.py ci` as a required check
  (`docs/examples/verify-record.yml`, #392); this repository's CI runs the same check on a forged and a genuine fixture (#401), and no check reads a real
  project's record unless an adopter adds the example workflow; an adopter must add it and protect
  the workflow file. Only the
  project steps (`run` and `tip`) run the approved test commands before it delivers an item. A person's own session has none of the headless
  denials, and the gate does not stop a person.
- **Git hooks can be bypassed** (`--no-verify`, deleting a hook, setting another hooks path), and a person
  decides whether to install them. The optional git hooks also let a commit through when `loop_gate.py` is missing from
  the path they were installed with (on a loop or project branch they refuse only when no python is on PATH); the Claude Code
  hook is the main layer.
- **It refuses a push that forces or deletes, and any push it cannot read word for word.** In a known production
  repo (and, in an item session, for a force, mirror, prune or delete, in any repo), on every branch, every word of a git command that pushes, including git's own options before the subcommand,
  must be plain literal text (letters, digits and `- _ . / : @ = + , %`; quoted text without a `$`, backtick or
  backslash is literal), so `git push origin "$BRANCH"` is refused by design. The words are then checked for `-f`,
  `--force*`, `--mirror`, `--prune`, `--delete`, a `+` refspec and a `:branch` refspec; a push run by `xargs` or
  `parallel` is refused, a `-c` setting with push in its value, or `--config-env`, is refused, and a command that git, `watch` or `parallel`
  runs is judged as a command. A command with a
  backslash-newline is read joined and with the line broken, and refused if either reading is. Not seen: a push run
  by another program (`python -c`, a script of another interpreter), a server-side force or delete (`gh api`, a repository setting), a config file a program edits before
  the push runs (a file-tool, shell or interpreter write to a known repo's `.git/config` is refused; an
  interpreter's path built at run time, by `os.path.join`, `+` or pathlib's `/`, is not seen), `git --exec-path=<folder> push` (it needs a planted program), and a push run by a program that reaches
  git another way (`ssh-agent`, a program's own code), or a push inside a script file a shell runs (`bash file.sh`,
  `sh < file.sh`). For a program the gate does not model (`unshare`, `runuser`, `chroot`, `strace` and the like), in a
  known production repo, the words from `git` on are judged as git and the words from a shell on as a shell command,
  and a substitution or variable followed by a push word is refused unread; a wrapper's command string (`su -c`,
  `script -c`, `flock -c`, `watch`) and `parallel ::: '...'` are read as whole shell commands; a push the command's own settings send to another
  address (`-c remote.origin.url`, `url.*.insteadOf`, an earlier `git config` or `git remote set-url`) and
  `git send-pack` are refused in a known production repo; see
  `docs/gate-layers.md`. The gate reads command text and cannot see every way a program can push: branch protection on
  the default branch is the backstop, and preflight check 4 reports what GitHub enforces there.
- **The GitHub rules that backstop it are yours to set.** [`docs/installation.md`](docs/installation.md#repository-rulesets-for-the-default-and-project-branches) gives the rulesets as `gh api` JSON, each setting tagged with its basis.
- **It is checked against what bash and git actually do.** `tests/gate_differential/` runs about 5,000 commands
  through real bash with stand-in git and wrappers (`sudo python3 tests/gate_differential/run.py`, Linux) and compares
  the gate's verdict with a reading of the arguments git receives; `tests/test_gate_differential.py` holds the gate to
  a fixed subset of those verdicts in every test run. The refusals left on correct commands are by design: a word the
  gate cannot read literally (a variable, a glob, `$'...'`, an unclosed quote), and a command whose folder the gate
  cannot see, which it reads as run in the repo: `su -l` or `su -` (they start in the user's home), `chroot` (it
  runs in its new root), and `find -execdir` or `-okdir` (they run in each found file's folder).
- **The close-time security review is a procedure, and the gate checks it only for a run that began one.** The ship
  skill starts the close security reviewer agent and `close_review.py check` names each open blocking row for a head.
  `loop_gate.py check pr` (`gate_rules.py`, through `close_review.pr_findings`) refuses a pull request for a standalone
  run when a close review was begun and a blocking row of its latest review for the pull request's head is open, or no
  review of that head is recorded; a run that never began one, with no trace of one, passes (an agent that never starts
  the review is not caught). A review is read per findings file, by its latest round, and a person's accept covers
  one row. Where the Agent hook ran for the folder, the head also needs the sealed answer of the plugin's close reviewer, and
  its blocking rows count whatever the files say; elsewhere an agent can still append a clean round. It can still run `accept-finding` itself from a process no agent is among the parents of, with the markers unset
  (SEC-1a, SEC-1c, #389, #388).
- **Only a person merges.** No agent approves, reviews or merges a pull request, and the gate refuses the
  commands that try. That is a rule the loop follows, and the gate checks it only in the ways listed.

A bypass that is listed there is a known limit, not a vulnerability. A way round the gate that is not listed, and
that lets an agent push to or merge into the default branch, change what the loop enforces, or read or write a
secret, is one: report it privately.

## Trust model: installing the plugin runs code from this repository

`/plugin marketplace add open-coder-ai/engineering-loop` follows this repository's default branch, and the
plugin's hook and scripts run on your machine. There is no signing key and no signed release, so a compromised
account with push access could serve you changed code, and nothing here would tell you. Read the diff before you
update, as you would for any dependency that ships executable content. CI pins each action by commit and the
Claude Code version it validates with by lockfile; that makes this repository's own checks reproducible, not the
plugin's distribution trustworthy by itself. Signing and tagged releases are not done yet.

The loop never installs [Chock](https://github.com/open-coder-ai/chock) or changes what Chock enforces; only a
person does that (see [`docs/chock-integration.md`](docs/chock-integration.md)).
