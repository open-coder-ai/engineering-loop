# Gate layers

For people: what the gate refuses, every variant it reads, and what it does not see. An agent that was refused reads
the short index, [`gate-layers.md`](../plugins/engineering-loop/skills/rules/gate-layers.md), in its place.

## Contents

- [The model](#the-model)
  - [Limits](#limits)
  - [Limits of the driver's records and sessions](#limits-of-the-drivers-records-and-sessions)
  - [Limits of a lean run](#limits-of-a-lean-run)
  - [A person's step taken without the person](#a-persons-step-taken-without-the-person)
  - [Records inside the project (`.engineering-loop/`)](#records-inside-the-project-engineering-loop)
  - [A feature session and the specs repo (layout 2)](#a-feature-session-and-the-specs-repo-layout-2)
  - [The base ref and added packages](#the-base-ref-and-added-packages)
- [The three layers](#the-three-layers)
  - [Commands the gate does not read](#commands-the-gate-does-not-read)
  - [Item sessions, git options and config, file tools](#item-sessions-git-options-and-config-file-tools)
  - [The project branch and a step's records](#the-project-branch-and-a-steps-records)
  - [State files, git settings and the plugin folder](#state-files-git-settings-and-the-plugin-folder)
  - [gh lookups, branches, pushes and commits](#gh-lookups-branches-pushes-and-commits)
  - [gh writes](#gh-writes)
  - [What leaves the machine](#what-leaves-the-machine)
  - [Secret files, git hooks and the check calls](#secret-files-git-hooks-and-the-check-calls)
- [The bar for a new refusal](#the-bar-for-a-new-refusal)
- [Limit: `check pr` and a close review that was never begun](#limit-check-pr-and-a-close-review-that-was-never-begun)

## The model

The gate stops a cooperating agent from a known wrong action: a force push, `--no-verify`, a push to the default branch,
a changed locked test, a write to the loop's state files. It reads commands best effort. It is not a sandbox: an agent
that deliberately hides a command in a shell construct the gate does not read is out of its scope. What holds against
deliberate evasion, and does not depend on parsing bash, in auto mode (the recommended `Permissions:` mode) is two
layers: the driver's own checks (the approval hash, the tests lock, the hash record of the status files, the merge check
on a fresh checkout, the guard scan at merge and the final gate; the build and verify skills also run the scan on
a task's diff, advisory only) and the person who merges. Strict mode's allow list adds a third
layer only where it works (Claude Code enforces it; a rule with a `*` inside it, such as `Bash(git -C * rev-parse *)`,
allows a wide set of commands; the list adds to the person's own Claude Code permissions, so a tool another settings
source already allows still runs). Strict mode is experimental: in live dry run 8 (2026-12-01, Windows) its allow list
denied 16 calls (15 Bash and 1 PowerShell, the judge session's included; `docs/runs.json`, `driver-8`): no rule allows `status`, `log` or `diff` after
`git -C`, ordinary shell tools (`cd`, `grep`, `ls`) in compound commands match no rule, and a script path built from a
shell variable cannot be matched. A way to evade the gate on purpose is recorded below as a limit, not closed shape by
shape. A narrow strict allow list, or an OS sandbox, is the path to a stronger guarantee; that is a design change,
measured by a strict dry run first.

The verifier's runs through `run_in_checkout.py` run in the verify box on Linux with Landlock (network outside the machine, writes outside the checkout and temp folder, reads of the home folder except listed tool caches, new unix sockets and, from ABI 6, signals to other processes are stopped; `/proc/<pid>/cmdline` and `status` are not, and git's config files are read-only); elsewhere the command runs without it and one line says so; the other places that run approved test commands have no box.

### Limits

Each class of evasion found in the review rounds that is still open, once, with the layers that still hold against it:

- **Project python in an item session (W2-30).** In `strict`, with the verify box here, a preflight python command gets no Bash allow rule, so the item session runs it only through `run_in_checkout.py` on a recorded checkout; the build stage's own working tree is not one (before `run_in_worktree.py`, below, a build command there was refused: measured exit 2, "no marker"). Still open: `auto` is unchanged, so its preflight python rules run unboxed; where the box is not available the rules stay and one line says so; a `.venv/bin/python` the preflight allows is covered only through that script; a non-python command such as `pytest` is not covered by this rule.
- **The build stage's runs in an item session (W2-30 Part 2b).** In `strict`, with the verify box here, the build stage runs its project commands through `run_in_worktree.py`: in the verify box, writes only to its work checkout and the temp folder, the preflight's allowed commands only, no folder argument. Still open: inside its work checkout a build command can write any file, its test files and the checkout's `.venv` included; the box does not stop that; `auto` is unchanged.
- **Loop state and the plugin directory written by the session's own user.** The loop home, the specs files and the plugin directory are written by the same user that runs an item session, so a write the hooks do not see works; a plugin edit is caught at the next `check_pin`, after the edited code ran. `preflight.py check` reports, for the identity preflight itself runs as, the loop home's owner uid and mode and a real create-and-delete probe in the loop home, the project folder and the plugin directory, the last only while no run is live (`separation: separated | not separated | unmeasured`). It also starts one small probe child (never an agent) with the environment, folder and uid an item session is launched with, and reports its create-and-delete probes of the loop home and the plugin directory as `state probe from session launch` lines. Detection, not enforcement: that child is not the session, and its hooks and sandbox are not in it, and `separated` is no protection. Still holds: the pin, the hash records, the person's review of the merge.
- **In a folder recorded with `loop_paths.py set --folder <folder>`, the hook judges the path-based rules only.** A
  PowerShell call is refused as in git mode. A write to a state file (`approval.json`, `status.json`,
  `tests-lock.json`, `item.json`) and a delete of a folder above one are refused only in the specs folder the record
  names with `--specs-folder`, wherever the session works (it may lie outside the recorded folder), and a second
  `set --folder <folder>` without the option keeps the one recorded (`--specs-folder` is required the first time: `set --folder <folder>` refuses without one), and the recorded folder itself is never
  searched, so production code with a `project/` folder is not touched. Every rule that needs git is absent there:
  the push, merge and commit rules, the git hooks, the tests-lock check at a commit. A write into the snapshot store,
  and a script that opens a locked test for writing, are not judged in any mode. A record that cannot be read refuses
  only a write of those four names inside a `project/` or numbered spec folder, in any folder, and a delete of a
  folder holding one, naming the file and the repair. The record itself, `folder-mode.json` in the loop's home, is guarded like
  `repos.json`: a write, redirect or delete of it is refused, and `loop_paths.py set --folder <folder>` writes it.
- **The read-back of protected git settings sees the state before and after a command, not between.** `gate_confread`
  reads the settings the text judge refuses to write (core.bare, core.hooksPath, core.fsmonitor, a key that names a program
  git runs, an include directive) with git itself, before every shell command and at each stage-end check, and
  refuses a value that differs from the first reading of the repo. A command the text judge cannot resolve that sets a
  key, runs a git command that uses it and unsets it again, all in that one command, leaves nothing to read. The
  first reading is the baseline, so a change made before the gate first saw the repo is not found. The keys a correct
  ordinary tool writes are not kept (push.default, extensions.*, remote.*.push and mirror, branch.*.remote,
  safe.directory): a tool that sets one is allowed by the read-back, and the text judge still refuses an agent's
  command that writes it. `filter.*.clean`, `smudge` and `process` are kept, except the exact values
  that the local install of git-lfs writes. A repo the gate has read has a second record (`config-seen/` in the loop home, beside
  `config-baseline.json`, both refused to every command and file tool): a baseline that is missing or unreadable for such a
  repo is refused until a person runs `accept-config`, never re-recorded. A check that finds no usable baseline reads the baseline and the marker again together under the baseline's lock before it refuses or records a first sight (a first sight writes the marker, then the baseline, under that lock), and refuses if the lock is not free within about 5 seconds. A command that deletes both through a form
  the judge cannot read still resets it (the same limit as `hook-seen.json`). An include file whose content changes while
  its directive stays the same, used in the same command, is not seen.
  A person who sets a kept key on purpose (a remote, an editor, `core.hooksPath` by an installer such as husky) accepts
  it once with `loop_gate.py accept-config`, which the agent runs with its Bash tool and the person allows at the app's
  prompt (the prompt names each key with its old and new value); the refusal prints the command with the machine's
  python and the script's path. Only that one command goes past the block: one line (spaces and tabs between its words,
  never a newline), no assignment before it, and a script that resolves to this plugin's own `loop_gate.py`; two
  commands, `PATH=<folder>loop_gate.py accept-config` and a look-alike file of that name stay refused. The baseline file, like `hook-seen.json`, is refused to every command and file tool by
  name; code that builds the path at run time and writes it is read as the gate reads any code, by its text.

- **Code the gate does not read.** An interpreter running a script file, or code piped into an interpreter, a binary or
  tool that calls git itself, a script file a shell runs. Still holds: the driver's tests lock, merge check on a fresh
  checkout, guard scan at merge (an item session's own scan is advisory) and final gate; strict mode's allow list, where it is used and works; the person who merges.
- **A script's `$1`–`$9`, `$@` and `$*`** (best effort). In a script the command runs, they are read as the words written
  on the line that starts it, and in a function as the words of each of its calls. Only plain words, and only where
  nothing can move them or hand them on unseen (`shift`, `set --`, `eval`, `case`, `$(…)`, `xargs`, a command named by
  a variable or in quotes); everywhere else they stay words the gate cannot tell, and are refused where a write is.
- **Code built at run time that the reader does not follow.** Code kept in a variable that a later expansion runs (an
  arithmetic subscript, `${x@P}`), shell syntax the reader does not model (zsh-only forms), and any construct in a
  person's own session outside a known repo. Still holds: the driver's checks; strict mode's allow list, where it is
  used and works; the person.
- **A write the gate's file matching does not see.** A program other than the six it reads for writes (`find -delete`,
  `xargs`, `unlink`, `tar -x`, `unzip -d`, git's `checkout -- .` or `clean` in the specs repo), an 8.3 short name, an
  alias made by `ln`, a substitution that builds the whole folder. Still holds: the driver's hash record of
  `status.json`, `status.md` and the project `tests-lock.json`, the approval hash, `verify-lock` and the merge check's
  history of a spec folder's tests lock; the person.
- **A change made earlier in the same command.** The gate judges the tree and the settings as they were before the
  command, following only a branch switch. Still holds: the driver's checks of the result; the person.
- **A tool the hook does not see.** A tool the hook matcher does not name (an `mcp__*` tool that writes files), or one
  a person adds to the matcher without a path extractor in the gate: only Write, Edit, MultiEdit and NotebookEdit have
  one (`FILE_TOOLS` in `loop_gate.py`), so any other tool reaches the gate with no path and is passed. Still holds:
  the driver's checks; the person; and in strict mode (experimental) a call that no allow rule covers is denied, but
  the session's list adds to the person's own Claude Code allow rules and a tool those already allow still runs.
- **Forms the gate reads as data (RUN3-GATE; best effort).** In a specs repo `git config` with `--get`, `--get-all`,
  `--get-regexp`, `--list` first, after any of `--show-origin`, `--show-scope`, `-z` and `--name-only`, is a read;
  `--add`, `--unset`, `--replace-all`, `--edit` and a set with a value are refused. The program text of sed, awk and
  grep, and awk's `-F` value, are not paths (a glob in them is not matched on disk), but a path they spell and every
  file operand are judged. A plugin script run as `python3 $M/<script>` is a read when `M` is assigned once as
  `M=<plugin>/scripts` and used only that way. A loop variable read (`$V`, `${V+x}`, `${V:-x}`) is a read; setting or
  unsetting the loop home is refused. A heredoc is found as bash finds it: a `<<EOF` inside quotes or a comment is
  text, the delimiter is the whole word (`EOF.X`, `END-X`), and a backslash (`<<\EOF`) quotes it. A backslash-newline in
  the body of a quoted heredoc is kept, as bash keeps it. Where the reader cannot tell, it finds no heredoc, and the
  lines after it are judged as commands. The body of a quoted heredoc that cat, tee or another plain reader takes alone
  on its line (a `cd` of a folder written out may come first) is data; a heredoc a shell or an interpreter reads, and an
  unquoted one, is judged as commands. Still holds: a script or program the gate cannot read.
- **`git -C` where the loop is not in use.** The rules that refuse `git -C` with a `$`, a backtick or a `{a,b}` outside
  the folder, and `git -C` with `-c` or `--config-env`, apply only where the machine has a link: a saved link or default
  specs repo, `ENGINEERING_LOOP_SPECS`, a folder-mode or dry-run record, an item session, or a record that cannot be
  read. With none of these, both pass in every folder. One line may hold a `$` or a backtick there too: a line that
  is only `git -C <folder> add` or `commit`, joined by `&&`, with each such sign inside single quotes, where it is a
  letter of a file's name.
- **A git option or setting the gate's tables do not know.** An option newer than its tables (refused only for
  `checkout`, `switch`, `restore`, `branch`, `worktree add` and `rebase`), a setting whose value git runs that is not
  on the settings list. Still holds: the driver's merge check and final gate; the person.

### Limits of the driver's records and sessions

- **Records rewritten together between runs.** A program that rewrites the status files, the driver's hash record
  and its anchors in the loop home between two driver runs, or between two `project_step.py` steps. A step checks
  the record when it starts and before each write: one edited in place since the step last wrote it (its hashes, its
  anchor, the process it names) stops the step, and so does a status that does not fit the recorded anchor. A record
  rewritten whole, with its write count moved on, reads as another step's write. Still holds: the approval hash and
  the tests locks in the specs repo's history, the merge check on a fresh checkout; the person.
- **A step or the driver pointed at another loop home.** `project_step.py`, like `project_run.py`, reads its hash
  record, its lock and its session markers from `ENGINEERING_LOOP_HOME`, and the specs repo from
  `ENGINEERING_LOOP_SPECS`. A caller that sets one to a folder it wrote, holding a record with the hashes and the
  anchor of an edited `status.json`, has that status adopted: `run --item` then delivered an item whose dependency
  never ran (reproduced). Another home is refused only while it holds no record that fits the status. The gate refuses
  a command that sets the variables for `project_step.py`, `project_run.py`, `check_backlog.py` or `loop_features.py`
  (see "A step's own records and environment"), unless the value is the session's own; a variable set where it cannot
  see is not refused. The same caller, writing a record there that holds no session launch, hides a session
  whose run was killed before the status named it. Still holds: the approval hash, the tests locks, the merge check on
  a fresh checkout and the suite before each merge; the person's review of the project branch at merge.
- **A session marker or a stop request changed in the real loop home.** Beside the hash record (`*.state.json`) the
  loop home holds one marker for each item whose session is being launched or runs (`*.session.json`), and a stop
  request (`*.stop`). The gate refuses a session's write, delete or move of all three (`RECORDS` and `MARK` in
  `gate_records.py`; the project-active gate tests cover each). A deleted marker hides no
  session: each launch is also written in the hash record, under the project lock, before the session is started,
  and closed there when the session has ended, so a launch on record whose marker is gone is still refused. Only the
  person's `project_run.py clear-session --item [W00N]` closes a launch a killed run left; it refuses while the run or
  the session on record is alive (process id and start time). Still open: a run killed after it started a session
  and before it recorded the session's process leaves a launch that names no process, which `clear-session` closes
  on the person's word that no session of the item is left. The stop request sits in the loop home too, beside
  `*.state.json`: `project_run.py stop` from an agent's shell never replaces a person's request, and once a step or
  the driver has read a person's request the stop is a fact of its own in `status.json` (`person_stop`), which no
  later stop, park or resume removes; only the person's `project_run.py resume --lift-stop` does. But a request
  deleted or rewritten in the loop home before a step reads it is never recorded as that person's stop. A write
  by a command or file tool the gate reads is refused (the same rule); one it does not read is the limit. Still holds:
  the hash record, for the launches and for a stop already read; the person.
- **A dry-run sandbox's stand-in preflight, taken by a step.** `project_step.py` has no preflight on its command
  line. In a dry-run sandbox led by an agent it runs `dry_run.py preflight` (the approval only; no git host, CI or
  agent probe) in place of the real preflight, and only when the record `dry_run.py start` keeps in the person's
  loop home (`dry-run-sandboxes.json`) holds that sandbox, the token in the sandbox's marker file and the agent as
  its lead, and only for the sandbox's own project: the project folder in the sandbox's `specs` repo and the
  production repo its `production` clone, beside its `origin.git`. A marker alone, a token that is not the recorded
  one, a sandbox led by the driver, another specs repo inside the sandbox, a production repo outside it and a real
  project all get the real preflight (tested). The limit: a caller that writes that record in the loop home, and
  builds a folder of that shape with a marker of the same token, makes a step skip the real preflight there. The gate refuses a session's write, delete or move of
  that record by name (the gate records tests cover it), so the limit is a write it does not read. Still holds: every other check of the step (the approval hash,
  the hash record, the tests locks, the merge check on a fresh checkout, the suite before each merge) and the person.
- **What an item session's environment holds.** `project_run.session_environment` starts the session with the names in
  `scripts/session_env.json` and those on preflight's `Session environment:` line, so a token or cloud credential of
  the driver's shell is not in it unless it is the agent's own login (tested: a stub session prints its environment).
  `ENGINEERING_LOOP_HOME` is passed (a path): dropped, the session would resolve another home than the driver and
  `gate_layout2.homes()` would not protect the driver's. The limit: this is the environment only. The session is the
  person's user, so it can still read `~/.config/gh`, a credentials file, the agent's saved login and the loop home by
  path, and a name on the list (the agent's login variable, a proxy URL that carries a password, `SSH_AUTH_SOCK`) is
  visible to it. Another agent's login names are unmeasured. Not a sandbox.
- **A session without the mark.** If Claude Code does not hand the driver's launch environment to the hook, an item
  session is judged as a person's, and a repo the loop does not know is not judged. For every call the matcher sends
  on a loop branch of a production repo whose input it can read, the hook counts what it saw in `hook-seen.json`
  (the one file of the loop's home that a lean run does not watch while its tests run: it holds counts and gives no
  permission; a test that writes the run's record is still told)
  (under a lock; a call waits while the lock changes hands, and is not counted, saying so on stderr, when one holder
  keeps it 10 seconds or a quarter of the hook's time is spent; a lock whose process, named in it, no longer exists
  is taken over at once on POSIX, and a lock that is a folder or a link is never waited for: the call is not counted
  and the folder is removed once it is 30 seconds old), and `dry_run.py report` checks it. Beside the
  totals it keeps the same counts for each `session_id` the hook input carries, so a run led by an agent can tell
  an item session's calls from the lead's; a call with no usable `session_id` is in the totals only.
  A `session_id` is kept only as 1 to 64 letters, digits and `. _ : -`, and a repo keeps its 50 newest sessions.
  On a refusal the hook adds a count under the session, by rule id (a refusal's fixed label, else `other`), never
  the command, a path or an argument; a busy lock skips that count at once, so a refusal is never slowed by it.
  The `retro` skill reads these counts and prints them per rule label and session, and the labels that never fired.
- **`preflight.py repo` in an item session.** It runs the commands a `preflight.md` names with no approval, so it
  is for intake in the person's own session. In an item session (the driver's item-session mark, or
  `ENGINEERING_LOOP_ALLOWED`) the gate refuses a command that runs it with the word `repo`, and `preflight.py`
  refuses itself. A session that unsets both, or reaches the script in a way the gate does not read, is not stopped.
  Still holds: the person.
- **A secret split or encoded** past the secret-file names and the guard scan's patterns. Still holds: the person.
- **The bootstrap push, taken without the person.** `git push [-u] origin <default branch>`, as its own command, is
  sent to the app's permission prompt (`gate_bootstrap.py`) instead of refused, naming the remote, the commits and the
  files; no grant is written, the person's Allow is the push. It is one line, spaces and tabs between its words (a newline
  makes it two commands, which are not sent to the prompt). It holds only while no split of the project has an
  `approval.json` or `status.json`, outside an item session, in a permission mode that assures a prompt, with commits
  origin lacks; any other spelling, any other push onto the default branch, and a headless run stay refused. The gate
  cannot tell who wrote the commits: the prompt lists them (subjects and file names, cut and with control characters
  escaped) for the person to read. A person who allows it has allowed what the prompt lists, nothing more; a commit made
  after the prompt is the next prompt. Still holds: the person.

### Limits of a lean run

A run without `--full` has no approved brief and no tests lock. The loop's home holds the run's record.

- **Commit:** refused before the build step, after `points.md` changed, with a secret or a loop file.
- **Push:** only at the run's end and with facts of exactly this tree; never with a secret, a broken old test or a
  serious guard finding.
- **Pull request:** the printed `gh pr create` line, its body holding the program's end block unchanged; with a security
  signal, a finished reader and no open blocking row.

Not seen: code in a script file, a web link a person follows.

### A person's step taken without the person

- **A repository's own agent settings.** A `claude -p` session asks nobody about them, so preflight, a project run and a
  lean run stop on committed hooks, permissions, environment, MCP servers and on agents, skills or commands that act,
  until a person accepts that exact content, the committed files those settings call included; `disableAllHooks` in the
  project's or local settings is refused. Limits: what a called script calls in turn is not followed, and commands are
  split into words, not parsed as a shell would; in the person's own settings `disableAllHooks` also silences this
  gate, which only `onboard.py doctor` names; files are read by line, not by a YAML parser. Claude Code only: what
  other agents load from a repository is not read.
- **A person's step taken without the person.** `check_backlog.py approve`, `lean_record.py accept-row`, `lean_commands.py accept-commands`, `loop_features.py ship`,
  `project_step.py reopen`, `loop_gate.py accept-config`, `records_accept.py accept-notes`,
  `close_review.py accept-finding`, `preflight_accept.py accept-check`, `preflight_accept.py accept-settings`, `dry_run.py clean --failed-too`, `onboard.py doctor --fix`, `folder_backend.py snapshot`, `specs_remote.py add` (the specs repo's first remote, at the address the prompt names; a remote added any other way there stays refused), and `project_run.py` `accept`, `amend` (also `amend --cancel`), `unpark`, `clear-session`, `resume --lift-stop`
  and `resume --approval HASH` (`person_step.STEPS`),
  run in an agent's shell only on a grant the plugin's hook writes when it sends that exact command to the app's
  permission prompt (`person_step.py`). A step is the plugin's own script, by its real path: another file with a
  step's name is a look-alike and is refused, and the prompt shows the script's full path. A grant is one file for each command line in `person-step-grants/` of the loop
  home, one live grant for each session (a session's earlier unused grant is deleted when it asks again, under a lock),
  and valid only for the session whose id the hook payload carried (`CLAUDE_CODE_SESSION_ID` in the step's shell,
  measured on Claude Code 2.1.337); a shell with no session id has no grant to use, and the old global grant file is no
  longer read. The steps read grants from `ENGINEERING_LOOP_HOME`, else from the account's home folder in the password
  database, never from `$HOME`, which a command can set. What the gate refuses, as far as it can read a command: a word
  that names the folder or a file in it (a glob that matches into it, a word built at run time that holds its name, a
  hard link to a grant), a write by the file tools, any command but a few that only look at names (`ls`, `cd`, `stat`,
  `du` and the like) that names the loop home or a folder above it, or runs in it (a search, an archive, a copy, a
  `find` piped to another program, `cd <home> && rg x`, a path fused to a flag such as `-o<path>`, a `file://` URL, an
  `@<path>` of curl), a glob with more than 20000 matches that starts in or above a guarded folder (never judged from
  some of its matches), and a command that sets, unsets or builds the name of `ENGINEERING_LOOP_HOME`, or sets `HOME`
  where a person's step is named, and a command that clears or sets `CLAUDECODE`, `AI_AGENT` or `CHOCK_AGENT_COMMIT`
  (`env -u`, `env -i`, `NAME=`, `unset`) and names a person's step script anywhere in its text, a `script -c` string
  included, as a text reading. The residuals, each held by the person's prompt and the account's file permissions
  only:
  - Still holds: code run from a script file is not read. A script the command writes through a heredoc is refused
    when it names a marker and does more to an environment than a plain read (`pop`, `del`, `clear`, `update`, `items`,
    `copy`, `dict(os.environ)`, `**os.environ`, an assignment, `env=`, `putenv`, `unsetenv`, `unset`, `env -`). Naming
    one in a list or a comment, and reading it, pass. A change made another way is not seen.
  - Still holds: a python, perl or node program that sets `ENGINEERING_LOOP_HOME` in its own environment and runs a
    step script, or joins a path from pieces at run time, is not seen.
  - Still holds: a read by the Read, Grep or Glob tools is not sent to the hook.
  - Still holds: a grant is not deleted when the person denies the prompt (whether Claude Code reports a denied prompt
    to any hook is unmeasured, and the plugin registers none).
  - Holds now, best-effort (STEP-ANCESTRY): clearing the markers no longer takes a step. Besides the markers the step
    reads its parent chain (`process_ancestry.py`): a `claude` process, or another listed agent (`codex`, `copilot`,
    `cursor-agent`, `droid`, `gemini`, `kimi`, `opencode`), among its ancestors is an agent's shell, whatever the
    environment says, so code that clears the markers without naming them (a name built from parts, `os.execve` with a
    fresh environment) still needs the hook's grant. In a person's own terminal, with no such ancestor, nothing
    changes. The read fails safe: a parent that exists and cannot be read (no `/proc` entry, no `ps`, no Windows
    snapshot), a chain that loops or is longer than 64, counts as an agent's. It reads `/proc` on Linux, `ps` on macOS
    and a toolhelp snapshot on Windows (a `node.exe` or other runtime ancestor is read by its command line, and one
    whose command line cannot be read counts as an agent's). Where a chain ends at pid 0 or 1 it also asks whether
    something hides what is above: a `/proc` that is not the kernel's procfs (checked by statfs), one that belongs to
    another PID namespace (`/proc/self` is not this process's own pid: root's `unshare -pf` with no new `/proc`) or has
    a mount over a process's own entries (`/proc/<pid>`, `/proc/self`), a user namespace that is not the host's
    (`unshare -U`, `-Urpf`, `-Urm`, and a rootless container's shell: a person there runs the step from the host), or
    a `/proc/1` in another PID namespace. Any of these counts as an agent's; the host's own namespaces, a rootful
    container's and a person's terminal do not. This is best-effort against an agent that builds a fake process
    environment, and it is not a boundary: root can bind-mount over `/proc`, or give a PID namespace its own `/proc`
    (`unshare -pf --mount-proc`), and the reads then say what it wrote. Code loaded into the step's own Python (`PYTHONPATH` with a `sitecustomize` module, `PYTHONSTARTUP`,
    `LD_PRELOAD`) can replace the check itself: the same cooperating-agent class, named and not fixed. The other layers still stand: the person's
    prompt and the one-use grant (a step with no grant is refused in the markers' own case), the gate's refusal of a
    write to the grant folder and of a command that names a step with the markers cleared, and the person's review at
    merge. Left, too: a step started so that no agent is among its parents is not seen (`tmux new-session -d`,
    `screen -dm`, `setsid`, `nohup ... &` and `systemd-run`, which the system gives to its reaper); with `/proc`
    mounted `hidepid=1` a person whose parent another user owns (sshd's privileged child, `su`, `sudo -u`) is refused
    with "parent process N could not be read" and the way out, because a root agent could `su nobody` and remount
    `/proc`: the person runs the step from a shell whose parents they own, or as the parent's user; and a step run
    with an environment that has no `CLAUDE_CODE_SESSION_ID` finds no grant to use, so it is refused even after an
    Allow.
  - Still holds: a session that sets `CLAUDE_CODE_SESSION_ID` to another session's value and finds that session's grant,
    or runs the step where the hook does not see it within ten minutes of a prompt the person denied, takes the step
    without the person; so does a person's own allow rule that Claude Code applies over the hook's `ask`
    (undocumented).
  - Still holds: the person's review of the project branch at merge.

### Records inside the project (`.engineering-loop/`)

- **The specs repo in the project's own folder.** Every rule on a specs repo holds there. Since a command on the project
  itself may now reach it, these are refused as well, only where records lie inside:
  - `git add` or `git stage` with a force whose paths take the folder, and `git update-index` with a path in it;
  - a commit whose index holds the folder, and a push of a commit that does: in the agent's hook and in the git hooks,
    on any branch and whoever commits;
  - `git clean` with two forces that reaches it (one force leaves a repository of its own alone);
  - a write of `.git/info/exclude` that drops the folder's line (any other edit of that file passes);
  - a `find` that names the folder and deletes, writes or runs a program there;
  - a patch, a copied folder or an archive unpacked in the project that holds a file of the folder, and `git mv`,
    `git worktree add` or a submodule into it.
- The folder is known by its id, so a project that was moved and not started again is covered too.
- A command that sweeps the whole tree without naming the folder (`find . -name '*.md' -exec ...`, `grep -rl | xargs`,
  `rsync --delete`) passes and may change or delete the notes: what a run goes by lies in the loop's home too, so it
  puts back what is gone, or stops and says what changed. Before a commit, a push or a pull request on a loop branch is
  judged, the gate holds the notes of the full path against that copy (`records_witness.py`); where the copy can't vouch
  for them, it refuses and says what a person does next (a small run goes by the loop's home alone, so there it is only
  said). The rules judge the locks, approvals and logs that look found (`records_looked.py`), and a pass counts only
  when nothing else in the folder was written meanwhile. A linked folder where features lie is refused.
- A project that tracks a folder of that name keeps it: its records go beside the project, and none of this applies.

### A feature session and the specs repo (layout 2)

- **A feature session in specs layout 2.** The driver runs each feature in its own checkout
  (`<loop home>/work/<project>/<feature>/`) and the app's `CLAUDE_PROJECT_DIR` names it. The gate judges a call as that
  feature's, by the checkout's place and not its branch, so leaving the branch does not end the session; and in that
  checkout it refuses a checkout or switch of a branch, `update-ref`, `symbolic-ref` with a value, `branch -m`. It
  refuses a command whose folder or words name another feature's checkout (or the work folder, which a glob or a
  remover would take whole), a write in the specs repo outside its own feature folder (another feature's `plan.md`,
  `result.json`, `verify.md`, `spec.md`, `feature.md`, `claim`, a split's documents), the state files at `[split]/` and
  `[split]/[feature]/`, and a second folder with a feature or split name in use. In the specs repo it runs from an
  allow-list: the reads, `fetch`, `push`, `add`, `commit` with its files named, `rm`, `mv`, a listing of branches, an
  unstage of its own files and `pull --no-rebase [<remote> [<branch>]]` (with `--no-edit`, `-q` or `-v` only: the merge
  the rules run when a push is refused because the remote moved; a conflict it leaves is the person's to settle);
  every other git command there (a checkout or restore of files, `apply`, `cherry-pick`,
  `merge`, any other `pull`, `rebase`, `clean`, `update-index`, a stash, a reset of anything else) is refused, as is a commit that
  names no file, `commit -a`, `-i` or `--amend`. A commit that names its own files leaves what another session staged
  staged. The `.git` folder of the specs repo (hooks, config, HEAD, index, refs) is not written by any session: a
  command that names a path in it, or runs in it (`cd <specs>/.git && git ...` is a command on the `.git`, as
  a git run with -C into it is), is refused unless it only reads (`cat`, `ls`, `grep`, `rg` without `--pre`, a `find` that
  acts only through such a program); there is no list of writers. The same holds for a path written as `$PWD/.git`, as
  a `${VAR:-default}` or `${VAR-default}`, inside a longer word, behind a glob in a `cd` target (one match), or inside
  a `sh -c` or `bash -c` string. A program that xargs, parallel or a `while read` loop runs on input the gate cannot
  read is refused when any word of the command line names a specs repo, its `.git`, the loop home or the grant folder,
  or when it runs in a specs repo or the loop home. Its `fetch` and `push` are the plain forms (no forced, deleted or
  locally written ref; options read as git reads them: a cluster of short ones, an abbreviated long one) and `grep`
  runs no program. Every git call on a specs repo goes through one runner (`loop_paths.run_in`, `harden`): the driver's, the step
  scripts', `check_tests_locked`'s, `verify_checkout`'s, `project_guard`'s, `loop_git`'s, the gate hook's own, and each git
  (or a program run in a specs folder that may run git, such as gh) any gate script starts during a hook
  (`loop_gate.run_in_time`). It runs with `core.hooksPath` at the null device (no folder to fill) and
  `core.fsmonitor=false`, with `GIT_CONFIG_*`, `GIT_EXEC_PATH`, `GIT_SSH*`, `GIT_PAGER`, `GIT_EDITOR`, `GIT_ASKPASS`,
  `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`,
  `GIT_COMMON_DIR`, `GIT_NAMESPACE`, `EDITOR`, `VISUAL` and `PAGER` removed from its environment and
  `GIT_CONFIG_NOSYSTEM=1`. Before its first git command there it reads the config files (`config` and `config.worktree`
  of the git folder, of a gitfile's target and of its `commondir`) as files and refuses, with restore steps printed and
  nothing restored, any key outside an allow-list: `core.repositoryformatversion`, `filemode`, `bare`,
  `logallrefupdates`, `ignorecase`, `precomposeunicode`, `symlinks`, `autocrlf`, `eol`, `safecrlf`, `longpaths`;
  `remote.<name>.url`, `fetch`, `pushurl`, `tagopt`, `prune`, `promisor`, `partialclonefilter`; `branch.<name>.remote`,
  `merge`, `pushRemote`, `rebase`, `description`; `user.name`, `email`, `signingKey`; `commit.gpgSign`, `tag.gpgSign`,
  `gpg.format`; `extensions.*`; `engineeringloop.*` (the dry run's own marks). A remote address, or a branch's remote, that names a helper (`ext::...`) is refused. A
  `.git` that is a gitfile is followed; a git folder or `commondir` outside the specs repo is refused. Later commands
  refuse when the config files, the alternates file or the hooks differ from their hash at that first command. The
  previous folder is followed with the folder (`~-`, `$OLDPWD`, `${OLDPWD}`, `cd -`); when it is not known (before any
  `cd` on the line) it names every folder the line visited and the start, and so do `popd` and a bare `pushd`.
  `$PWD` and `${PWD}` are the command's folder, never the hook process's. A relative `cd` target is also judged under
  every `CDPATH` entry the line or the environment gives. `<(...)` and `>(...)` are read as commands of their own and
  are one word of the command they are in, so `xargs -a <(...) rm` is an xargs run on unknown input. A `cd` target
  is judged from the folder the `cd` runs in. The driver's `.lock` and `.lock.break`
  are not created or deleted by `touch`, `mkdir` or an acting `find` either. A run's tests lock
  (`[split]/tests-lock.json`, keyed by feature) is judged only for a split that never had a lock and has no feature
  merged; any other is refused until `check_tests_locked` reads one. A final pull request of a split is judged by
  `project_verify` on the split's folder. The main clone is no work checkout, so a feature session that names it is
  judged as it was. The residuals:
  - Still holds: a path or an alias a program builds at run time (a git alias, the index file named in the
    environment, a python or node program that joins a path) is not seen.
  - Still holds: a file the Read tool opens, and a program the gate does not read (a script file), are not seen.
  - Still holds: an archive unpacked into the specs repo that carries a `.git/hooks` member is not seen; the driver
    never runs such a hook (hooks are off for it) and refuses the changed `.git/hooks`.
  - Still holds: a person's own git in the specs repo runs its hooks and config. The driver's and the step scripts' git
    there never reads the account's config: `GIT_CONFIG_GLOBAL` is the null device, `XDG_CONFIG_HOME` the null device, the system config is off. What of `~/.gitconfig` and the XDG file reaches it is passed as `-c`
    options, listed by git as files and cut by an allow-list: `user.name`, `email`, `useConfigOnly`, the line-end and
    file-mode settings, and credential helpers only as
    the bare name of a built-in one (`store`, `cache`, `osxkeychain`, `manager`, `manager-core`, `libsecret`, in the
    order given, an empty reset included) or as `!gh auth git-credential`. A key the specs repo's own config sets wins.
    Where gh is signed in (its `hosts.yml` names github.com) and none of those helpers is gh's, the loop's own git also
    gets `gh auth git-credential` for `https://github.com` alone, asked after the account's helpers, with the gh of an
    absolute folder of `PATH` outside the project. It is left out when the repository's own config sets `http.*`,
    `url.*`, `credential.*`, an include or a proxy, or `GIT_SSL_NO_VERIFY` is set. Nothing is written to any setting.
    Every other key is dropped and named once on stderr: a person whose https push to the specs remote needs another
    helper, a `url.*.insteadOf` or an `http.*` setting must use ssh or a built-in helper for it.
  - Commits and tags the driver or a step script makes in a specs repo are unsigned: it passes `commit.gpgsign=false`
    and `tag.gpgsign=false` and never passes `user.signingkey`, `gpg.format` or any `gpg.*` program, because the signing
    program belongs to the account and is not passed (a person who signs everywhere else still gets their identity on
    a specs commit, and the commit does not fail with "cannot run ssh-keygen"). The settings are not reported as dropped.
  - Every git the loop's scripts run (a specs repo or the production repo: the driver's fetch, pull and push, the
    gate's own calls) has `GIT_ALLOW_PROTOCOL=https:ssh`, so a remote that is a local path or a `file://` address, whose
    hooks (pre-receive, update, post-receive) would run on this machine, is refused. `file` is added only when every
    local path the command or the repo's remote settings (`remote.*.url`, `pushurl`, `branch.*.remote`, `pushremote`,
    `remote.pushDefault`, and the `<base>` of `url.<base>.insteadOf` and `pushInsteadOf`, which is the address a
    remote is rewritten to) name is in `local-remotes.json` in the loop's home, which the driver writes (a dry run lists
    its sandbox's own origin, and removes it when the sandbox is cleaned) or in the process's own list of a repo it
    fetches from itself; the repo's config grants nothing, and the gate refuses a session's write to the record. The
    same holds for a path given as `--repo` (or an abbreviation of at least `--rep`) of a push and for a remote
    setting given with `-c` or `--config`; a `file://` address keeps its `?query` in the path, as git does, so
    `file://<trusted>?x` is not the trusted path. A remote setting given with `--config-env` is never read, so it
    allows no `file`. The system and global config count as remote settings too, whether found by git's own search or named by
    `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` or the `GIT_CONFIG_COUNT` pairs. A program run in a specs repo (`gh`,
    `sh`) gets `https:ssh` only for the git it starts; a trusted local remote is reached through the loop's own git.
  - The driver's git in a specs repo is pinned to the repo itself (`--git-dir` and `--work-tree` of the specs repo, and
    `GIT_DIR` and `GIT_WORK_TREE` for a program such as `gh` run there), so a repository nested in a folder of the specs
    repo is never discovered, whichever folder git is told to work in. A `.git` entry found anywhere under a specs repo
    (other than its own) makes the first git command of a process refuse, with restore steps and nothing removed for
    the person. The scan of a specs repo by `guard_scan.py` and its blob readers are routed the same way. The one nested repository
    that is allowed is the driver's own verify checkout (`verify_checkout.py prepare` and `suite_clone.checkout`: under
    the specs repo's `.run/verify` by default, else in the `--into` folder or the temp dir): the folders this process
    made, or that `verify-checkouts.json` in the loop's home lists, are not looked into by that scan, and git in one is
    pinned to that checkout's own `.git`. Git in every one of them, wherever it is, runs as git in the specs repo
    does: before the process's first git there, `loop_paths.guard` reads its config as a file and refuses (with
    restore steps, nothing removed) a key outside the allow-list, an address that runs a helper, a config it cannot
    read or a `.git` that leaves the checkout, and a git file that is not what git needs: a `.git`, gitfile, `commondir`,
    `config` or `config.worktree` that is a link, a named pipe, a socket or a device (checked with lstat, read bounded
    and opened without following a link or blocking, so a pipe fed live cannot make git read what the check did not),
    and, for the specs repo, takes a hash of its config and its hooks tree, which a later
    command that finds changed refuses (a checkout's config is read again at every command instead, because the loop
    writes allow-listed keys there itself); the hooks path is the null device, fsmonitor is off, the environment is
    cleaned and the account's config is not read. The loop itself writes only allow-listed keys there (the clone's
    core, remote and branch keys; the cut of origin is taken as the loop's own change). The record is a list of
    places, never a grant: a place a session listed by hand is checked the same way, one whose config holds a filter
    or any other key outside the allow-list is refused, and a listed repository that fails the check inside a specs
    repo is a nested repository for that scan. The gate also refuses every session kind's write to the record
    (as for `local-remotes.json`). It was kept, not dropped, because `verify_checkout.py status` and `clean` and the
    verifier's `run_in_checkout.py` run in other processes than `prepare`, which a process-local list cannot serve; the
    config check, not the record, is what keeps a program from running. `verify_checkout.py status` guards a folder that
    carries `prepare`'s marker as a checkout whether or not the record lists it.
  - The gate refuses, for every session kind, a `cp`, `mv`, `rsync`, `install` or `scp` of a directory that is or holds
    a `.git` into or under `<specs>/.run/verify`, any unpacking (`tar -x`, `bsdtar`, `unzip`, `cpio -i`, `pax -r`,
    `7z x`) whose target (`-C`, `--directory`, `-d`, `-o`, else the current folder; read as the program reads it: `unzip -qd
    dir`, `tar -xvC dir`, `tar xvCf dir a.tar`, `--direc=dir`) is there, and a copy or move whose `-t` or
    `--target-directory` (in a bundle, `cp -rt`, or an abbreviation) is there, and any `rm`, `rmdir`,
    `unlink`, `shred`, `mv` or acting `find` of a recorded checkout (or a folder holding one under `.run/verify`:
    `.run`, `.run/verify`, the specs repo). A write of `.gitattributes` or any other file inside a checkout stays
    allowed, on purpose: with no filter, hook or program-running key in the config, which the check above guarantees,
    it runs nothing. Still holds: a test run that changes a checkout's own config to a key outside the allow-list
    (a hooks path, a filter) makes the driver's next git there stop with restore steps; the gate does not
    see a swap or a removal done by code in a script file, `python -c` over a built path or a word built at run time
    (the config check holds then); Windows was not run. A gitfile and a `commondir` are read as git reads them: one
    plain `gitdir: <path>` (or `<path>`) line, at most one newline after it, UTF-8, no control character, no blank at
    either end of the path; any other form is refused, never normalised. Git never opens a verify checkout's or the specs repo's own config:
    each git command the driver runs there (`loop_paths.run_in`, the gate's bounded `subprocess.run`, `loop_git.py`,
    `preflight.py`, the guard's change and blob readers, and `gh` run in the specs repo) runs on a
    private git folder (a fresh 0700 folder in the temp dir): its own `config` is an empty file, the settings the loop read
    and checked against the allow-list travel in git's environment (`GIT_CONFIG_COUNT`, `_KEY_n`, `_VALUE_n`), HEAD
    (a `ref: refs/heads/<name>` the loop carries, or a commit id; anything else is refused), packed-refs, the index (with
    its original time), `shallow` and the refs tree are copies, and the objects are the real ones read through
    `GIT_ALTERNATE_OBJECT_DIRECTORIES`. Every file is read through folder descriptors, never following a link, and a link,
    pipe or odd name at any level of refs/ or objects/ (a pipe as `objects/info/alternates` too) is refused. The `.git`
    gitfile, `commondir` and `config.worktree` are never read by git (a `commondir` is followed by the loop). the remote and config
    subcommands of git, and `gh`, need the settings in the repository's own file, so for those the private config holds the checked
    bytes. A work checkout a session can write (read for a question by `loop_git.py`, `preflight.py` and the guard's readers) gets the same copy with the
    settings outside the allow-list dropped, not refused. After the command what it changed is applied to the real git
    folder through folder descriptors opened with O_NOFOLLOW at every level: new objects, refs, HEAD, the index, and the
    settings it wrote only if they pass the allow-list (a setting it removed is not applied), each only if the real file is
    unchanged since the copy (else refused, the file named). The objects are copied first and every change is checked before
    one is written, so a refusal never leaves a ref, HEAD or index that names an object that is not there; when git had moved
    HEAD, the work tree is put back by `reset --keep` to where HEAD was (a local change is kept). A merge, rebase, cherry-pick or revert that stops on a conflict
    is aborted in the private copy, and a command that leaves unmerged paths without a state file (`merge --squash`) is
    undone with `reset --merge`, and nothing is applied. "As before" is never claimed unchecked: the message says no path is
    unmerged and HEAD and the refs equal what they were (checked), and that the work tree was reset by git, not compared
    file by file; when that check fails it says the undo could not be verified and the work tree was not. A command that
    may change the repository holds a lock in the loop's home for the whole call, as git's own `index.lock` makes two
    writers wait; readers take none (`symbolic-ref` is a reader in its read form, one name and no `-d`/`-m`, and takes the lock when it writes HEAD). The wait counts against the
    caller's own time limit (a call with no timeout at all waits at most 900 s, and a line on stderr names the lock file
    after 2 s of waiting and every 30 s after) (the gate's clock, a preflight call's `timeout`, a git call's limit) and ends in a timeout, not
    a hang; the earliest of the nested deadlines counts, and when the one that ran out is the gate's own, the hook
    refuses the command (a question that swallows the timeout as "no answer" never reads as an allow). Caveats: with a relative `ENGINEERING_LOOP_HOME` there is one lock folder per working directory, so two
    sessions in different directories do not exclude each other; on Windows no lock is taken; lock files are never
    removed; a lock file that cannot be opened is a refusal naming it; `SQUASH_MSG` is not carried back from the private
    folder; a specs write by an agent session that does not go through the loop's own git (native git in a script)
    takes no lock. A real `index.lock` in the git folder refuses a command that changes the index, with
    git's own message; a `reset` whose mode (the last of `--soft`, `--mixed`, `--hard`, `--merge`, `--keep` before a `--`)
    is `--soft` is not refused, `clean` never is (git's own `clean` takes no index lock), and a `merge` that turns out to
    change nothing is (the limit: the loop cannot tell it from one that writes without running it). The read form of
    `symbolic-ref` is one name (what follows a `--` is a name, never an option); any other form takes the lock. A work-tree file that was not 0644 or 0755 (a 0444 file) gets its mode back when a command is
    rolled back. Ref names are carried exactly as git's own ref-name rules accept them (`fix#123`, `a=b`, non-ASCII), never
    a name with `..`, a leading dot, `.lock`, a control character or a space; a name the loop cannot carry refuses before
    git runs. The repository format (version, `extensions.*`) is the one thing the private `config` file carries
    besides the checked settings in git's environment. A sha256 repository is supported for the commands below, which
    the tests run against native git with the same answers (status, diff, add, commit, checkout, cherry-pick, merge,
    reset, rm); the index is read with the object name's length from `extensions.objectformat`, and an index the loop
    cannot read to the end (a format or version it does not know) is refused by the commands that need it, never read
    as clean or as a conflict. A config replaced
    during the command quarantines the repository (every later command refuses until the driver clones it again; per
    process). `worktree`, `submodule`, `gc`, `maintenance`, `repack`, `prune`, `stash`, `bisect` are refused there. A
    verify checkout with a nested repository (a `.git` folder or file below the top) is refused like the specs repo, when it is there
    before the command (see the same-user writer below).
    Measured, 100 driver git commands each, against a writer launched detached (`setsid`) from a script written into the
    work tree and swapping `.git/config` (and in a second run HEAD, `config.worktree` and `commondir`) between a clean and
    a planted file as fast as it can: the planted program ran 0 times, for a verify checkout and for the specs repo and
    for each of those call sites; before this change it ran in 23 and 15 of 100. A gated session can launch such a writer
    alone: the gate reads a command's words and cannot see what a script it wrote does once launched detached.
    NOT closed, whatever the doc above says is refused: every "refused" in this item holds without a concurrent same-user
    writer. The private folder is a same-user file in the temp dir, and git reads its `config` (empty, or the checked
    bytes for the remote and config subcommands and `gh`) once the command starts, and the work tree's nested
    repositories after the loop looked. A detached same-user process that watches for the folder wins the race, and a
    gated session can start one. Worst measured case, 100 `status` commands per repeat: a watcher spinning over the temp dir
    ran the planted program in 77 of 100 (reviewer, specs repo; 58, 61, 63 and 53, 59 in the other repeats), and a watcher woken
    by inotify on the creation of `loop-git-*` in 100 of 100 in every repeat (reviewer). Mine, same code, three repeats each
    (verify checkout; specs repo), on an idle 4-CPU machine (load average 0.4): spinning 4, 3, 1; 2, 2, 3; inotify on
    creation 0, 2, 0; 1, 0, 0; inotify on the checkout's own `.git` 0, 0, 0; 1, 1, 0; on the same machine busier (earlier
    runs) spinning reached 27 and 17; with all four CPUs saturated by other processes my watcher was starved too and
    the count was 0 of 100 in every row. So the rate depends on the machine, its load and the watcher, from 0 to 100 of 100,
    and is not zero. An independent watcher writing inside `loop-git-*` (reviewer, three repeats of 100 calls
    each, 4 cores, load average 0.5 to 14.5): status 6, 20, 15; diff 11, 3, 17; diff --cached 14, 18, 17; add 9, 8, 13;
    commit 5, 17, 8; checkout 5, 13, 13; log 0. A process that wrote only in the loop home (not in the checkout or in
    `loop-git-*`) ran hooks in 325 of 6,000 calls while the hooks path was a checked empty folder there; the hooks path is
    now the null device and nothing in the loop home is read by git. A writer active against the private folder leaves it
    behind in most calls unless the loop removes it again: removal retries up to five passes within 2 s and names the
    folder on stderr if it is still there. Measured with a hostile same-user writer filling every new private folder
    (reviewer, e583eb5): 5,223 of 6,000 calls left a private folder behind, none with no writer, and no traceback. A
    nested repository renamed into the work tree once `loop-git-*` exists (a gitlink in the index): status and diff ran
    its planted filter in 100 of 100 before the gitlink check and 0 of 100, three repeats each, since: status, diff (but
    except a diff that provably cannot look into a work tree: `--cached`, `--staged`, or exactly two full commit
    ids, in an argv whose every option is a known one that takes no separate value (`--src-prefix <id>`, `-U <id>` are
    not known: a full id after them is an option's value, not a revision), whatever `--` pathspec follows; `diff --raw` and
    `diff --raw HEAD` read the work tree and are refused), add, commit, stash, reset, checkout, switch, restore, rm, mv, merge
    and pull are refused while the index holds a gitlink in the untrusted checkouts (the specs repo and the verify checkouts; a
    session's own work checkout, read through the loop's git helpers, has no such refusal: a changed submodule is
    reported by git there; ACCEPTED EXPOSURE, not closed (owner decision): a filter planted in a nested repository's
    config inside a session's own work checkout runs through the loop's `status` and `diff` there, as it runs for the
    session's own commands; the refusal is for the specs repo and verify checkouts, where the loop does not trust the
    checkout; the user's own linked worktree and `--separate-git-dir` checkout run like any other work checkout, unless their git
    folder is, or is inside, a specs repo or a recorded verify checkout: then the loop refuses it, as it refuses a work
    tree whose `.git` names one of those), an uninitialised one (a submodule never cloned) as well as one
    with a repository in it, because telling them apart means reading the work tree, which a writer can change, so a changed submodule is never
    reported clean (a refusal, not a wrong answer: a repository with a registered submodule gets no `status` from the
    loop's readers). A writer on the
    real `.git/config` alone: 0 of 100, three repeats, for a checkout and for the specs repo. The proper fix is an
    operating-system boundary: a mount and user namespace in which the private folder exists only for the command
    (`unshare -Urm` works on this machine; `bwrap` is not installed; CI runners and the other supported systems are
    unmeasured), a container, or another user for verify runs; a separate-user verify mode is a later, optional item.
    Also not covered: a program other than git that runs git in the specs repo other than `gh`; git's own writes through a
    link a watcher puts into the private folder while git runs (the loop's sync-back never follows one). Every driver
    git has one deadline for the whole call, snapshot and sync-back included (900 s; 600 s in `verify_checkout.py`; 10 s for the
    account's config; 20 s for one blob of the guard's reader, which kills git when it passes), and a pipe where HEAD, the
    index, `packed-refs`, `shallow` or `objects/info/*` should be is refused before any git runs on the repository. Objects
    have no size cap (they are copied in chunks); the files of the git folder the snapshot reads, the index among them,
    are capped at 64 MiB, a config file or a gitfile at 1 MiB.
  - The gate refuses, in a specs repo and for every session (a feature session, the main clone, a shell with no
    session), the commands that change what git runs there: `config` (other than a read: `--get`, `--get-all`,
    `--get-regexp`, `--list`), `remote` (other than `-v`, `show`, `get-url`), `init`, `gc`, `maintenance`, `hook`,
    `submodule`, `worktree` (other than `list`) and `grep` with `-O`; and a repository made anywhere inside a specs repo
    (`init`, `clone`, `mkdir` or a write of any `.git` path below its top). The reads (`status`, `log`, `show`, `diff`,
    `grep`) stay allowed. The path is judged by where it resolves, never by asking git, which would find the nested
    repository first.
  - Still holds: the gate refuses a session's write to `~/.gitconfig`, `~/.config/git/**` and `$XDG_CONFIG_HOME/git/**`
    by Write and Edit and by the words of a command it can read (a redirect, a writer, `git config --global` or
    `--file` naming one); it does not see code in a script file or a path a program builds at run time, and the
    person's own terminal is not gated. Allowed on purpose: `git config --global user.name <value>` and `user.email`
    (nothing runs from them), and a `--global` write that goes to a file that is not the account's (a `HOME=` or
    `GIT_CONFIG_GLOBAL=` word before the command, with a value the gate can read). Every other `--global` key and
    every raw write to the files stays refused.
  - Still holds: the forms of a write to the account's config that the gate cannot read ahead of time: a path built by
    a substitution (`$(echo ~/.gitconfig)`, `~/.git$(echo config)`), a glob over the folder (`cp a ~/.config/g*/config`),
    and a link made first and written through (`ln -s ~ h; echo >> h/.gitconfig`). Harmless to the loop's own git: the
    runner reads nothing of the account's files but `user.name`, `user.email`, `useConfigOnly`, the line-end and
    file-mode settings and built-in credential helper names, as `-c` options.
  - Still holds: a write target the gate cannot resolve (a variable, a substitution, a built word) is refused only
    where the line is in, or names, a specs repo, the loop's home or the grant folder; elsewhere it passes.
  - Still holds: a dry run's sandbox is the one `dry_run.py start` recorded in the loop's home; a repo's own
    `engineeringloop.*` settings decide nothing for the gate.
  - Still holds: the folder before the line began (the shell's own `OLDPWD`, from an earlier command line) is not
    known to the hook, a `CDPATH` set in a startup file or built at run time is not read, and the directory stack of
    `pushd` and `popd` is not tracked (any folder the line visited is judged).
  - Still holds: the driver's checks; the person's review at merge.

### The base ref and added packages

- **Nothing in the item session stops it moving the base ref the tests lock is read against.** The gate does not read
  every way a program with no git writes a ref (a file into `.git/refs`, an edit of `packed-refs`, a replace ref); a way
  to do that on purpose is a limit, not closed shape by shape. What holds is a state check outside the session: the run
  step records the project branch's commit when an item starts (`base` in `status.json`, under the driver's hash
  record) and, at delivery, reads the branch again from origin. It parks the item, naming both commits, in two cases:
  the recorded base is no longer in the branch's history (a rewind, a swap); or a commit after the recorded base, up to
  the branch's tip, is held by no merged item's `base..commit` in `status.json` (what every feature's driver of the
  project records) and a range in `outside` that no person has removed still names it. A person reads the range,
  removes it from `outside` in `status.json` and runs `accept`; until then a rerun, a catch-up (`project_step` refuses
  to start one) and a `tip` check do not clear it. A base that did not move, or moved only by drivers' deliveries,
  parks nothing. Every git the loop runs to judge has replace objects off and no graft file. Limits: a single-item run
  with a local origin has no run step standing outside the item session, so nothing compares the bases there; an item
  whose recorded `base` is empty (a `status.json` from before it was kept) is not checked; a commit a driver delivered
  on top of a foreign one counts as delivered with it, because the driver's checks ran on that whole tip.
- Added packages: a project run lists each package an item's commits added in the final record and never parks for one;
  a single-item run keeps the call the skill tells (`select_checks.py diff`).

## The three layers

Read this when a gate call refuses, or when installing git hooks (setup). `loop_gate.py check commit`, `check pr` and
`check merge` are run every time, as the rules say. `check pr` and `check merge` read the checked-out branch and its
upstream; with `--branch loop/[name]` they fetch origin and read `origin/loop/[name]` against the base branch's
remote-tracking ref instead, so the answer does not depend on what the clone has checked out (a failed fetch is exit 2,
a branch origin lacks is refused, every other refusal stands). The gate runs in three layers, and each has a limit:
- In Claude Code the plugin runs the gate as a hook before every Bash, PowerShell, Monitor, Write, Edit, MultiEdit and
  NotebookEdit call, and refuses a shell command that breaks a rule (`git commit`, the other commands that make a
  commit, `gh pr create`, `gh pr merge`, and the writes below). It reads the command's text before it runs, so it
  stops the ordinary wrong commands early and refuses some it cannot read. It judges the tree as it was before the
  command, and it cannot see every way of building a command: it is a guard against mistakes, not a boundary. In a
  known production repo, on every branch and a detached HEAD, it refuses what it cannot read; the refusal says to write git and gh out
  in full: do that, never route round it. What it cannot read is a program or subcommand built at run time, a script
  it cannot open, and `eval` or `sh|bash|zsh -c` whose script is built only from `$(...)`, backticks or `$VAR`.
  It also reads the commands that `git bisect run`, `git submodule foreach`, `git difftool -x` and
  `git -c core.fsmonitor=` run. It reads `#` comments as bash does, and it refuses a git or gh command whose quoting it
  cannot read (an unclosed quote, or `$'...'` and `$"..."` words, except as the value of `-m`). It does not see other
  interpreters or binaries that call git, or changes made earlier in the same command, except a branch switch: after
  `git checkout <branch>`, `-b`, `-B`, `--detach`, `git switch` or `git worktree add` with a later `cd`, a push of `HEAD`,
  `@` or with no refspec is judged as the branch the command switched to, and refused when that branch is not named
  (a tag, a commit, `-` or a worktree), and a `merge`, `commit`, `cherry-pick`, `pull`, `rebase` or `am` after a switch to
  the default branch is refused. A path restore (`git checkout -- <paths>`) is no switch.
- A push after `git worktree add <dir>` in the same command, from `<dir>` (a `cd` or `-C`), is also judged as a push of the
  repo the worktree was added to, so `git worktree add ../w main && cd ../w && git push origin main` is refused.
- Where git cannot answer for the repo a folder is in (a corrupt or unreadable config, a `.git` file pointing at a missing folder, dubious ownership, `GIT_DIR` naming a folder git cannot read), found from any folder inside it, the gate judges the folder as a loop repo with an active project and refuses every git and gh command there; every git and gh refusal there names the unreadable repo, git's reason and that a person repairs it (the cause and steps come from the sub-agent in `guardrails.md`, as advice only; non-git refusals in that folder no longer carry a note), and writes to `.git/HEAD`, refs and worktrees, and the commands the gate cannot read, are refused as in a loop repo with a project. The one read that still runs there is `rev-parse --git-dir`, with at most `-C <path>` before it and nothing else on the
  line: the stuck-repo sub-agent in `guardrails.md` reads git's own reason from it. A repo git can open, a bare one included, is not stuck. `check commit`, `check push` by hand exit 2 there.

### Commands the gate does not read

- Values a call makes itself (`gate_values.py`). Derived assignments, function arguments and plain substitutions are
  read; loops, `if`, `case`, `read`, `eval` and the like keep the old reading.
- Unread constructs (`gate_unread.py`, `gate_reads.py`, `gate_reads_uses.py`, `gate_reads_forms.py`). In a known production repo or a dry-run sandbox, on every
  branch, and in any folder of an item session, it refuses the whole command, unread, when it has a process
  substitution `<(...)` or `>(...)` (unquoted), or a command substitution `$(...)` or backtick (unquoted, in double
  quotes, or in the body of a heredoc whose delimiter is not quoted) that it does not read, whatever the program
  (`git merge-base $(python -c ...)`, `python -m unittest $(...)`, `git -C <repo> rev-parse <(...)`). It reads a
  substitution that is one command, or a pipeline (`|`) of commands, each from this list: `cat`, `head`, `tail`, `wc`,
  `pwd`, `date` (only `+FORMAT`, `-u`, `-d STRING`), `nproc`, `basename`, `dirname`, `printf`, `echo`, `whoami`, `uname`, `which`,
  `type`, `command -v`, `mktemp` (no option but `-d` and `-t`, and a template only under `/tmp` or `/var/tmp`, or a
  bare name with `-t`), `cut`, `tr` and `grep`, `sort` and `uniq` (no `-o`, `--output` or `--compress-program`, no
  output file), and git `rev-parse`, `log`, `show`, `status`, `describe`, `merge-base`, `rev-list`,
  `ls-files`, `symbolic-ref` (one operand at most), `branch --show-current` and `config --get KEY`, with git's options
  only from a fixed list (`-N`, `-n`, `-q`, `-s`, `--oneline`, `--format=`, `--pretty=`, `--show-toplevel`,
  `--abbrev-ref` and the like; no `-c` before git's subcommand, `--exec-path`, `--output` or `--ext-diff`). It has no redirect but a
  heredoc with a quoted delimiter into `cat`, no `;`, `&&`, `||` or `&`, and no nested substitution; each command in it
  is also judged on its own. A command with more than 200 live substitutions (`$(`, backtick, `<(`, `>(`, quoted
  heredocs and single quotes not counted) is refused at once, in the hook's one line for a command over its time,
  because each one is a command the gate runs the rules on; a hand-written command holds fewer than 20. Where the
  output lands:
  - A value the gate computes itself, in the folder the command starts in, is written in literally and the command is
    judged as written: `pwd`, `nproc`, `git rev-parse --show-toplevel`, `--abbrev-ref HEAD`, `--git-dir` and
    `--show-prefix`, git `branch --show-current`, git `symbolic-ref --short HEAD`, and `basename` or `dirname` of a
    literal word. It may land anywhere: `git push -u origin "$(git branch --show-current)"` is judged as a push of
    that branch, `cd "$(git rev-parse --show-toplevel)"` as a cd there, `make -j$(nproc)` with the count. A value after
    a `cd`, `pushd` or `popd` earlier in the same command, or one that is empty or not plain text, is refused.
  - Any other read substitution may land only as a whole argument of `echo` or `printf` (not `printf -v`) whose
    command's output goes nowhere else (no pipe, no `>`, `>>` or `&>`, not in a `(...)` subshell), as the value of a
    commit or tag message (`-m`, `--message`), as the `--body`, `-b`, `--title` or `-t` of `gh pr create`, `edit` or
    `comment` or `gh issue create` or `comment`. `git commit -m "$(cat <<'EOF' ... EOF)"` passes. Anywhere else (a
    ref, a refspec, a flag, the program word, a `-C` folder, a config key or value, a path, a redirect's file, a
    here-string's word (`<<<`, which lands on stdin), `eval` text, part of a longer word) it is refused:
    `git push origin "$(cat b.txt)"`, `eval "$(cat x)"`, `echo "$(cat x)" | sh`. The script of a `sh -c`, an `eval`
    or a `trap` is read by the same rules, and a name shadowed outside it stays shadowed inside it.
  - A `for NAME in $(...)` list is read only when it is git's own path listing (git's `ls-files`,
    `diff --name-only` or `--name-status`, `ls-tree --name-only`, with literal arguments or pathspec globs),
    the loop's output is not piped, redirected or in a subshell, the body holds no other loop, and `$NAME` is never
    the program a command in the body runs (first, or after `env`, `command`, `exec`, `xargs` and the like). The
    variable is then a word the gate cannot read in the body (`git push origin $f` is refused).
  - A substitution that stands for its words is judged as those words: `$(which X)` or `$(command -v X)` with a
    literal name X, as the program word (first, or after a launcher such as `unshare`, `env`, `sudo` and their
    options), is read as X, so `$(which git) push --force` is judged as `git push --force`, and anywhere else the
    landing rule applies; `date` with no argument, `nproc`, and `wc -l`, `-c` or `-w` at the end of a pipe print a
    fixed shape (letters, digits, spaces, colons) and are read as a placeholder of it anywhere, `eval` text included;
    `date` with one `+FORMAT` of conversions and separators only (no literal letter but `T`), with `-u` or `-d STRING`
    (a `--since="$(date -d yesterday +%F)"` of a log, a `-b "loop/$(date +%s)"` branch name), and `mktemp` in its
    allowed forms print a fixed shape (digits, names, separators, a path under the temporary folder) and are read as
    a placeholder of it anywhere, so `d=$(mktemp -d)` passes;
    `$(echo WORDS)`, plain `echo` with no option and WORDS of literals and `$VAR` or `${VAR}`, is read as WORDS
    (`cd "$(echo $R)"` as `cd "$R"`). `date` with an option that is not `-u` or `-d`, a format with a literal letter
    (`date +git`), `wc` with a file, and `echo` with an option or any other construct stay plain readers.
  - One plain shape (`gate_reads_inert.py`, best effort, in a repo git can read). A substitution that none of the above
    reads is also read when the whole line is nothing but: `cat`, `echo`, `printf` (a literal format of text), `head`,
    `tail`, `wc`, `ls`, `grep`, `sort` and `uniq` (no file to write, no value in their words), `basename`, `dirname`,
    `test` and `[` (one string or file test, values quoted), each written as a bare word; a lowercase `name=$(...)` of
    such commands, used as `$name`; these joined by `;`, `&&`, a line end or `|`, with `>` or `>>` only into a relative
    `.txt`, `.log`, `.csv` or `.out` file. Inside `$( )` there is one command or one pipe, and in the words of `echo`
    and `printf` a file's text is a whole word. Anything else in the line keeps the refusal.
  - A Python script of the line (`python3 -c`, or a heredoc with a quoted delimiter) that is made of a closed list of
    calls, with each path it writes one plain string, writes only those paths (`gate_judge_specs_code.py`); in any other
    script every string counts as a path, as before. The list holds `os.walk`, `os.listdir`, `glob.glob`,
    `os.environ.get`, `os.path.expanduser`, `raise SystemExit` and `Path.home()` as text given to `print` or `str`; beside
    a heredoc script only `git diff`, `status` or `log` may stand, perhaps cut by `head` or `tail`.
  - `name=$(READER)` (a lowercase name, the substitution the whole value, the assignment's output going nowhere else)
    is read: the text is held in a variable the gate cannot read, so a later command that runs `$name`, passes it
    to a shell, `eval`, a wrapper (`env`, `xargs`, `find`, `sudo`, `command` and the like), `git` or `gh`, pipes it on, or
    comes before the assignment, makes the whole command refused. A name that git, a shell or a proxy reads
    (`GIT_*`, `PATH`, `http_proxy`, any capital name) is not read.
  - An argument: git's own path listing (as for a `for` list) is read as one path where it is a whole argument of
    `git add`, or of `git diff`, `log`, `show`, `blame`, `status`, `ls-files`, `rm`, `restore`, `checkout` or `reset`
    after `--` (a path named like an option cannot reach one); a gh `pr`, `issue` or `run` `list` is read as one
    number where it is a whole argument of `gh pr view`, `checks` or `diff`, `gh issue view`, or `gh run view` or
    `watch`. Both only where the output goes nowhere else (no pipe, no redirect). Every other command, `git push`,
    `commit`, `config`, `-c` before the subcommand and `gh api` included, keeps refusing a substitution as an argument.
  - `$((...))` is read when it holds only numbers and operators, and names a variable only when the same command text
    set it to a plain number first (`n=0; ... n=$((n+1))`): bash evaluates a variable's value again inside arithmetic. `git merge-base A B` with literal A and B, and
    `git rev-parse REV` (with only `--verify`, `-q` or `--short`) of a literal REV, print a hash, read as a
    placeholder of one anywhere: `git diff $(git merge-base HEAD origin/main)` passes.
  - None of this holds in a command that can change what a name runs or how a word splits: one that defines a
    function (`name()`, `function name`) or an alias, runs `source` or `.`, `enable`, `hash`, `shopt`, `set -o` or
    `set +o`, or assigns or exports `PATH`, `BASH_ENV`, `ENV` or `IFS`, or names an exported function (an `env`
    argument, assignment or `export` with `BASH_FUNC_`, `%%` or a `() {` value). There every substitution is refused
    unread.
    The check reads the command's text with heredoc bodies and comments taken out, so a quoted message that mentions
    them refuses too.

  Text in single quotes, in `$'...'`, after a `#` comment or in a heredoc with a quoted delimiter (`<<'EOF'`) is
  literal and passes. It also refuses `sh`, `bash`, `dash`, `zsh` or `ksh -c SCRIPT` given words after the script
  (`sh -c 'exec "$@"' _ git commit --no-verify`), which the script reads as `$0`, `$1` or `"$@"`, directly or behind
  a wrapper (`timeout`, `env`), and a shell that reads its script from another program's output
  (`{ cat x; } | sh`), a here-string (`sh <<<...`), a file named by a variable, or a file the same command wrote
  (`exec >f; ...; bash f`, `echo x > f; sh < f`), unless one `printf` or `echo` of literal words wrote it, which is
  read as that script (`printf 'echo hi' > r.sh && bash r.sh` passes). `xargs` running `sh`, `bash`, `dash`, `zsh`
  or `eval` (also behind `env` or `command`) is refused: its script or words come from input the gate does not read
  (an `xargs wc -l` fed by git's `ls-files` passes). `at` and `batch`, which run a script from stdin or a file later
  and outside the hook, are refused where the loop works, as `xargs sh` is (`at -l`, `-d`, `-r` and `-c` pass). The
  command string of `nix-shell --run|--command`, `npx -c|--call` and `npm exec -c|--call`, and the command after
  `direnv exec <dir>` (judged in that folder), are read as `sh -c` text and a wrapper are. A shell fed a heredoc, or one file the gate reads (`sh < f`, `cat f | sh`),
  is read as that script, and is silent when the file does not exist. In an item session all of this holds in every
  folder, a repo the loop does not know included, and so does the refusal of an `eval`, `trap` or shell `-c` whose
  script is only a word the gate cannot read (`eval $f`, `bash -c "$f"`, `trap $f EXIT`). Not refused: a variable whose value is code a later expansion runs (an arithmetic subscript
  `a[$x]`, `${x@P}`), a script file a shell runs that the command did not write, and any of these in a folder the
  loop does not know in a person's own session.

### Item sessions, git options and config, file tools

- Item sessions. The driver starts each item session with `ENGINEERING_LOOP_ITEM_SESSION=1` in its launch
  environment; a command the agent runs cannot change its parent's environment, and no file in the checkout carries
  the mark. In a marked session, in every repo, known or not: a push that forces, mirrors, prunes or deletes (its
  words, or `remote.<name>.mirror` or `remote.<name>.push` when it names no refspec) is refused, as is `--no-verify`,
  `-n` or `-c core.hooksPath` on a commit or push, and a commit of a secret-named file (staged, or added earlier in
  the same command); a `git checkout` or `git switch` onto the default branch (`main`, `master`, the settings'
  default, `origin/HEAD`), by any spelling git expands to it (`heads/main`, `refs/heads/main`, `origin/main`), by
  name, `--detach`, `-t` or a remote branch, is refused, and so is any commit while HEAD is the default branch;
  git's `branch -f`, `-M` or `-C` and `update-ref` onto the default branch are refused, and so is a push whose
  destination is the default branch (`HEAD:main`, `work:heads/main`, `x:refs/heads/main`); a checkout, switch,
  `branch -f|-M|-C`, `update-ref` or push whose ref word the gate cannot read (`$B`, a glob, a brace list) is refused
  unread (a path after `checkout --` is no ref). Not refused: a commit on
  a detached HEAD at another commit, and a commit on, or a push to, the default branch of the session's own specs
  repo (the one `ENGINEERING_LOOP_SPECS` names, or the person's saved link for the production repo the session works
  in; never a repo a file in the checkout names), which the skills commit and push directly; every other rule still
  holds there. A person's own session has no mark and is unchanged. Whether Claude Code
  passes its launch environment on to the hook is unmeasured; if it does not, an item session reads as a person's.
- Git's options are read once, as git's parse-options reads them (`gate_gitargs.py`, from the option lists of
  git 2.46 and 2.56.1): a bundle of short flags (`-qB main`, `-yx cmd`, `-fqm`), a value attached or apart, and a long
  option abbreviated to a prefix only it has (`--force-creat`, `--exe=`, `--del`, `--mov`), for `checkout`, `switch`,
  `restore`, `branch`, `worktree add`, `rebase`, `difftool` (and `mergetool`, read with difftool's options) and `add`.
  Every rule that reads one of their flags, values or operands reads it this way: a reset or move of a loop branch or
  the default branch, a switch, a branch made from a start point, a restore's `--source`, the command of
  `difftool -x|--extcmd` and `rebase -x|--exec`, and what git add's `-A`, `--all` or `-u` stages. In a known production repo or
  a dry run, an option of `checkout`, `switch`, `restore`, `branch`, `worktree add` or `rebase` that the command does
  not have, or that abbreviates more than one, is refused unread (git refuses it too), except that an abbreviation
  only a newer git's option makes ambiguous (`--del` beside 2.56's `--delete-merged`) is read as an older git reads it,
  and git branch's `--delete-merged` option (git 2.56, which deletes the branches a pattern matches, `--dry-run` or
  not) is refused wherever a loop branch's delete is, since the gate cannot tell which branches go; `difftool` hands the options
  it does not know to `git diff`, so those pass, and its `--extcm=` is read as `--extcmd`, as an older git would.
  `git commit`'s options are not read by this table: `--no-verify` and its prefixes, `-n` in a bundle, `-a`, `-i`
  and its paths are read as before. `filter-branch` reads its `--*-filter` options exactly, as its own shell script
  does. In an item session `difftool`, `mergetool` and `filter-branch` are refused in every repo: they run commands
  from options and settings (`difftool.*.cmd`, `mergetool.*.cmd`) the gate does not read; so is `worktree add` with
  `-b` or `-B` onto the default branch, or with it as the commit to check out. The tables hold every option the
  installed git lists in its `--help-all` output, hidden ones included, with its kind, and named options of a
  newer git (`rebase --trailer`, `worktree add --relative-paths`); a test checks the tables against git.
- `git config` is read once (`gate_config.py`), in git 2.46's subcommand form (`set`, `unset`, `get`, `list`,
  `rename-section`, `remove-section`, `edit`, read when it is the first word that is not an option) and the older
  option forms (`--add`, `--replace-all`, `--unset`, `--unset-all`, `--get…`, `--list`, `--edit`, `--rename-section`,
  `--remove-section`, a bare key, a key and a value), with bundles (`-zl`), abbreviations (`--repl`, `--remove-s`)
  and every `--file`. Every config rule reads its action, key and location from it: the `core.hooksPath` write, an
  alias definition, `remote.*.push`, `remote.*.mirror` and `push.default`, the remote and command settings below,
  `--global`, `--system` and include paths, and a dry run's mark, so `git config set core.hooksPath x`,
  `git config unset engineeringloop.dryrun` and `git config remove-section engineeringloop` are judged like their
  older forms. In a dry run every `remove-section`, `rename-section` and `edit` is refused. In an item session every
  config rule and every rule on a `-c` setting before git's subcommand (a value that runs a push or a command, a transport setting) holds in every
  repo, known or not, through one switch (`judges_config`).
- A git setting whose value is a command git runs (the one list in `gate_commands.py`, SECURITY.md names it: the
  fsmonitor, pagers and editors, external diff and textconv, merge drivers and filters, ssh and askpass, credential
  helpers, gpg programs, hooks paths and hooks, tool and browser commands, `sendemail.*`, an alias starting with `!`)
  and a variable naming one (`GIT_EDITOR`, `GIT_SEQUENCE_EDITOR`, `GIT_PAGER`, `PAGER`, `EDITOR`, `VISUAL`,
  `GIT_SSH`, `GIT_SSH_COMMAND`, `GIT_EXTERNAL_DIFF`, `GIT_ASKPASS`, `SSH_ASKPASS`, `GIT_PROXY_COMMAND`) is refused
  wherever the config rules judge (a known repo on a loop or project branch or a detached HEAD, any repo of an item
  session), whatever its value and however it is
  set: `-c`, `--config-env`, `GIT_CONFIG_COUNT`, a config write, a `VAR=` prefix, `env`, an assignment or
  `export`. An editor or pager set to exactly `true`, `:`, `cat` or nothing passes. Known and kept: `--conflict
  main` is not read as a ref (git refuses it), and file-tool keys named `dest` or `filename` are not read as paths
  (no Claude Code tool uses them).
- Known limits of the git network and config checks, kept as they are because an item session cannot reach them (no allow rule of the
  headless session matches them, so dontAsk denies them; test_headless_rules asserts that): git send-pack and fetch-pack
  with --receive-pack or --upload-pack, a raw git -c remote.origin.uploadpack pull without -C, a variable set by bash -c,
  declare -x, xargs env or find -exec. A person's own session
  has none of these denied, and the gate does not stop them there. Widening an allow rule makes them reachable: add the check first.
- A file-tool call is judged by every path key its input carries, at any depth: a key whose name, case aside, ends in
  `path`, `paths` or `file`, or is `target` (`file_path`, `notebook_path`, `path`, `filePath`, `paths`, each item of
  a `paths` list), so a state file named by `path` is refused like one named by `file_path`, and a path key whose
  value is not text is refused unread. An MCP tool (`mcp__*`) reaches the gate only if the owner-only hook matcher
  names it, and is judged by path only if the gate also has a path extractor for it (see "A tool the hook does not
  see").
- The hook command refuses on every branch when the gate process stops with a non-zero exit (the gate exits 0 for
  every verdict), and refuses on a loop or a project branch (`loop/*`, `project/*`) only, never on main or any
  other branch, when no python is on PATH.
- It reads Bash commands only as text. The hook also receives the `PowerShell` tool's calls (the payload's `tool_name`), whose
  syntax it cannot read (backtick escapes, the `&` call operator, other quoting). In a known production repo (any
  branch) or in a dry-run sandbox it refuses such a call unread and says to run the command with the Bash tool. Anywhere
  else it reads the call's words as paths (a word with a separator, a `~`, a drive or `.`/`..`, resolved against the
  call's folder; a variable or an expression is not read, best effort) and refuses it unread when one of them is in a
  repo the loop knows, a dry-run sandbox or a folder-mode project (`git -C <repo> push --force`, `Set-Location <repo>`),
  or is one of the loop's own state files (the file-tool rule); a call that names no such path stays silent, so
  ordinary Windows work is untouched. Known limit: inside a known repo every PowerShell call is refused, a harmless
  `Get-Date` too, because the gate cannot read PowerShell to tell it from a push. A payload with no `tool_name` is
  judged as Bash.
- A patch is read the same way for every agent: the `*** Add File:`, `*** Update File:`, `*** Delete File:` and
  `*** Move to:` lines (a leading space or tab, or quotes round the path, are read) and a unified diff's `+++`, `---` and
  `diff --git` lines name the files it writes, and each is judged as a file-tool write. This covers every tool whose name
  holds `patch` (Codex `apply_patch`, Droid `ApplyPatch`, Copilot `apply_patch`, Cursor `ApplyPatch`, OpenCode `patch`
  and `apply_patch`), whatever key holds the patch text, and a shell command that names `apply_patch` (a heredoc or an
  argument) in any agent. Cursor `Delete` is judged as a write and `EditNotebook` as a notebook edit. A patch that names
  no file passes. Unmeasured: each vendor's real input shape (`hooks/AGENTS-HOOKS.md`), and whether a vendor's own
  patch tool accepts an indented header.
- On a `loop/*` branch (not `project/*`, a name any repo may use), in a repo the gate has no link record for (the loop home's `repos.json` is
  missing, or the loop home is not the one `loop_paths.py set` wrote), a git or gh command, wrappers followed, is refused
  with a message naming the repair; any other command, and any other branch, is untouched. A corrupt `repos.json` is
  refused as before.
- On Windows the gate reads a Bash command twice: as it reads a Windows path (a backslash in a path stays in the word)
  and as Git Bash runs it (a backslash escapes the next character, `~` is `$HOME`, where Python takes `USERPROFILE`),
  and refuses the command if either reading is refused, so `rm .git/hoo\ks/pre-commit` is judged as the hooks file it
  removes.

### The project branch and a step's records

- **The project branch rule** (`gate_project*.py`, read by `loop_gate.py`). In a known production repo that has a
  project (its specs folder holds `project/approval.json` or `project/status.json`, or the loop's home holds the
  driver's hash record or lock for it, `project-run/<project>-<tag>.state.json` or `.lock`, which `project_run.py start`
  and `project_step.py start` write before the project branch exists and which stay when the specs files are removed, moved or checked out of the working
  tree; a file the gate cannot look at counts as there; where
  the specs folder cannot be found, a `project/` branch there or on a remote as last fetched counts instead), on
  every branch and in every session, a `project/*` branch moves only
  through `project_step.py run` (the refusals name it), which moves it in its own process. The gate refuses every git command that would
  move one here or on the remote (commit, merge, cherry-pick, revert, am, pull, rebase, reset on it; `update-ref`,
  `symbolic-ref`, `branch`, `checkout -b`, `switch -c`, `worktree add -b` naming it; a fetch or push refspec, or the
  stored push and fetch settings, landing on it) and every gh command that would (`gh pr merge`, `pr update-branch`,
  an api merge, ref or contents write, the GraphQL mutations that write a ref or merge). A command is judged in the
  folder it runs in (after `git -C`), with its aliases resolved; one that follows a checkout or switch in the same
  command line is judged on the branch checked out and on the branch switched to, and refused if either is a
  project branch. A file a `gh api` value names (`-F x=@file`, `--input`) is read from the command's folder; one the
  gate cannot read then (stdin, missing, written earlier in the command line) is refused. Also refused there:
  - a git subcommand that is neither git's own command nor one the rule reads: git runs a program named
    `git-<name>` from `PATH` for it, and that program run by its own name is refused too;
  - a write, delete or move, by a file tool or a shell command (as the state files below), of a file git keeps refs
    in: `.git/refs/**`, `packed-refs`, `HEAD`, `reftable/**` and a linked worktree's, and a stopped rebase's
    `git-rebase-todo` (its `exec` and `update-ref` lines run when the rebase goes on); a read passes. A rebase's
    continue or skip is refused while that list holds an `exec`, `x` or `update-ref` line, or cannot be read;
  - a `git config` write (set, add, replace, unset, edit, rename or remove a section) of a setting that decides
    which ref a later command writes: `remote.*`, `branch.<name>.*`, `url.*`, `include.*`, `includeIf.*`, `alias.*`,
    `push.default`, `rebase.updateRefs`, `rebase.instructionFormat`, `core.hooksPath`, `init.templateDir`,
    `core.attributesFile` (in every scope: an attributes file binds paths to a filter or diff driver git runs),
    `core.worktree`, `core.bare`, `extensions.refStorage`, and
    `core.editor` or `sequence.editor` given anything but `true` or `:`;
  - a change of an existing remote's address or name (the `set-url` and `rename` forms of the remote subcommand);
    a remote added under a new name is refused too: in an item session in any repo, and otherwise in a known repo
    on a loop or project branch or a detached HEAD (in a person's session, in an unknown repo or on another branch,
    it passes);
  - a rebase, or a pull that may rebase, while `rebase.instructionFormat` is stored, and an interactive one while
    a stored `sequence.editor` or `core.editor` is anything but `true` or `:` (the stored settings are read with the
    push and fetch settings).

  In project mode an item opens no pull request (`gh pr create` from a loop branch whose spec folder has an
  `item.json` is refused); the final pull request from the project branch into the default branch keeps its rule.
  A pathspec after `--` of a command that only reads (log, show, diff, blame, grep, status and the like) is not
  read as a file written, so a look at the history of a path inside the git folder passes.
  Limits: a repo with no project is not judged by this rule, so there a branch named `project/x` is a branch like
  any other. The rule can be switched off by whoever removes both specs files and both files in the loop's home:
  the gate refuses the removals it reads (below), not the ones it does not. The driver's lock is not protected,
  and the hash record of a project that started in another specs folder, or under another saved name, is not
  found. A clone of the repo made by the agent is not a known repo: a push of a project branch from inside it
  (clone, then push from the clone) passes. A git folder is known by its name `.git`, so ref files of a bare repository or a git folder given
  another name are not seen; a ref moved by another program (curl, a script that calls the GitHub API or a git
  library, `hub`, `glab`), by a script the command runs, by a hook file in a stored `core.hooksPath` folder, or on
  the server (a workflow, a bot, auto-merge set before) is not seen; the option tables follow git 2.43, and an
  option a newer git adds is refused until they are regenerated. Still holds: the step's own checks
  before it merges, the final gate, and the person who merges the final pull request.
- **A step's own records and environment.** Everywhere, a command that runs `project_step.py` or `project_run.py` is refused
  when the command sets `ENGINEERING_LOOP_HOME` or `ENGINEERING_LOOP_SPECS` to anything but the session's own value (and
  `run_in_checkout.py` with `ENGINEERING_LOOP_ALLOWED`, `run_in_worktree.py` with `ENGINEERING_LOOP_FEATURE` or
  `CLAUDE_PROJECT_DIR`, the names the driver sets for an item session: a value that is the session's own passes, the
  plain command passes):
  as a prefix, through `env` (`env -u` and `env -i` too), or by an earlier assignment, `export` or `unset` in the
  same command line. Where the session sets no `ENGINEERING_LOOP_HOME`, the loop's home is a folder in the person's
  home folder, so `HOME` (and `USERPROFILE`) set to another folder for such a command is refused the same way. Not
  seen: a variable set by a file the shell sources, by `declare` or `set -a`, by `export -n`, by `read` or
  `printf -v` and a later export, by `export VAR+=`, by an export whose name a variable holds; a step run through
  xargs or from an interpreter's own code (python `-c` with exec or subprocess); a copy of the script under another
  name; a variable set inside a script the command runs. In the loop's home, the per-item session markers
  (`project-run/<project>-<tag>-sessions/<item>.session.json`) and the stop request
  (`project-run/<project>-<tag>.stop`) are refused like the driver's hash record below (write, delete, move, a
  delete or move of the folder they are in); `project_run.py stop` writes the stop request in its own process. So is
  `dry-run-sandboxes.json` in the loop's home, the record of the sandboxes a person's own dry-run command made:
  a step takes a dry run's stand-ins only where that record proves the sandbox, and `dry_run.py` writes it in its
  own process. A session driven by hand reads the person's loop home, so the gate and `verify_checkout.py` (not the
  other scripts, which run through `dry_run.py exec`) take a recorded sandbox with no saved link to have its `specs`
  folder. `exec` runs `verify_checkout.py`, `run_in_checkout.py` and `loop_gate.py` with the person's loop home, so
  the checkout `prepare` records is the one the hook and a direct call look up; before any other script, and in
  `report` and `clean`, it copies the sandbox's checkouts from the person's record into the sandbox's (never back:
  a record in the sandbox makes no folder a checkout for the person's home). The gate also reads in a sandbox's own
  home that a close review was begun (it only adds a rule), but no approval. So is `hook-seen.json` (and its lock file), which only the hook writes; and a command that runs
  `loop_gate.py hook` itself is refused everywhere, because a hook input piped into it would count a call that was
  never made (`loop_gate.py check` is the way to judge a command); `dry_run.py exec` refuses it itself, for an agent
  with no hook. These files, and the files git keeps refs in,
  are also refused when a glob in a redirect target or in a written path names them on disk, through `unlink` and
  `rmdir`, and by a delete or move of the loop's home or a folder above it. Not seen, for these files and for ref
  files alike: `find` with `-delete` or `-exec`, a name handed to xargs, an archive unpacked into the folder
  (`tar -C`, `unzip -d`), `rsync` of a folder onto the folder, a file a program opens by itself (awk's own output,
  `curl -o`, `wget -O`, `sort -o`, `shred`, `touch`), an interpreter that builds the path, a copy of
  `loop_gate.py` run under another name, and anything a script the command runs does. The gate lowers how often
  these files change outside the loop's own scripts; it does not make them unwritable: an agent that can run a
  program can write a file. Still holds: the driver's hash record catches a changed `status.json`, and the person
  reads the final record.
  Four more ways to these files are read. A brace word is expanded as bash expands it before a written or removed
  path is judged (`rm <record>.jso{n,}`, `rm -rf .git/ref{s,}`). A bare `cd` is followed to the home folder, so a
  relative path after it is judged there (`cd && rm -rf .engineering-loop`). A git command run in the loop's home,
  or with `-C`, `--git-dir`, `--work-tree` or any word naming a path in it, is refused whatever it does: the home is
  not a repository, and the init subcommand there followed by the clean subcommand removes the records. A specs repo
  kept in the home is a repository, and git there passes: the home's own `specs` folder (the setup skill's default)
  and a specs repo the person's settings name, when it is strictly inside the home and not in `project-run`; a word
  of the same command that names the home or another path in it is still refused. And `loop_paths.py set` in an
  agent's command is refused while the repo has a project (looked for before the change, under every specs repo and
  folder name its link is saved by) when it would change the link: a new specs folder, a new folder name,
  `--default`, an option given twice or a word a variable builds; a new link would point the rule at a folder with
  no project in it, and a person runs it. A set that names the specs folder and the folder name the repo is read by
  now (the run skill's step 0) changes nothing and passes. One broad rule covers what the gate does not follow, a `for` loop, a function,
  the positional parameters, a variable, `while read`: a command line is refused whole when any word of it (quotes dropped, braces
  expanded, a glob matched on disk, the value after an `=`) names one of the driver's records, a session marker,
  `hook-seen.json`, a project's `approval.json` or `status.json`, the folder those records are in, or, where a
  project is, a file git keeps its refs in, and the line also holds a remover or a writer that may get that word:
  `rm`, `unlink`, `rmdir`, `mv`, `cp`, `truncate`, `shred`, `tee`, `dd`, `install` or `ln` (as a word, so also as
  an argument) when one of the words after it in its own simple command is not plain literal text (a variable, a
  positional, `"$@"`, a substitution, a glob, `{}`), when it sits in a loop's or a function's body (after `do` or
  `{`), or when xargs, parallel or find's `-exec` hands it words; `while read`; or a `>` or `>>` whose target a
  variable or a substitution names. A remover or a writer whose words are all plain literals gets those words and
  no others, so only they are looked at for it: a read of a record beside a removal of another file passes
  (`cat <record> && rm -f tmp.txt`, `cat <record> | tee copy.json`). A word that `rm`, `mv`, `cp`,
  `tee` and the other programs read by their own words take as an operand is left to that reading, so a copy of a
  record out stays a copy. A line that only reads (`cat`, `ls`, `stat`, git's log subcommand, `grep`,
  a script of this plugin) passes. Still not seen: `find` with `-delete` or `-exec` and a name handed to xargs when
  the line does not also name the file (`find <home> -name '*.json' -delete`), python `-c` and any interpreter
  that builds the path, a heredoc fed to `bash` whose words a variable builds, `shred` or any remover reached
  through a variable that holds its name (`x=shred; $x -u ...` names no remover), a path built from parts
  (`d=<home>; rm -rf $d/project-run`), a relative name after a `cd` into a folder a variable names, a `cd` done by
  a function or a sourced file, a remover the list does not hold (`perl -e unlink`, git's rm subcommand, `touch`, `sed -i`
  inside a loop), and git's checkout, switch, reset or read-tree subcommands run inside the specs repo, which take the
  project's files out of the working tree (the driver's record then keeps the rule on).
  Two more readings, for the file rules above and for git in the loop's home. A word written as `$'...'` (ANSI-C,
  decoded), as `$"..."`, or as `${name:-word}`, `${name-word}`, `${name:=word}`, `${name=word}`, `${name:+word}` or
  `${name+word}` is also read as the text it may name, in the command itself and in the text of a shell `-c` or an
  eval, so `rm $'<record>'` is judged as `rm <record>`. And `ln` is refused when its target is the loop's home, its
  `project-run` folder or a folder of session markers, a record or a file the loop protects, a project's folder in a
  specs repo the settings name (or the specs repo or a folder of it above a project), or, where a project is, a file
  or folder git keeps its refs in: a path is judged by the file it names when the command is read, so a link made
  and used in one line (`ln -s <home> h && rm -rf h/project-run`) would not be followed; a link made by an earlier
  command is followed. Still not seen: a link made another way in the same line (`cp -s`, `cp -l`, python's
  `os.symlink`, a mount), a link to a folder above the loop's home, `${name/pattern/text}` and the other expansions
  that build a word from a variable's value, and a `$'...'` word in a script file the command runs.

### State files, git settings and the plugin folder

- In a known production repo, on every branch, it refuses a shell write (redirect, `tee`, `sed -i`, `cp`, `mv`, `rm`, `truncate`, `dd of=`, or an interpreter command, python, node, deno, perl or ruby, whose words, heredoc body or piped-in text writes and names the file, whatever its flags; `ruby -i` like `perl -i`: best effort, a path the code builds at run time with `os.path.join`, `+` or pathlib's `/` is not seen) to the project's `status.json`, `status.md`, `approval.json` and `tests-lock.json` and to a spec folder's `item.json`, `tests-lock.json` and `.run/run-log.jsonl`; the loop's own scripts write them. For `cp`, `mv`, `ln`, `install`, `rsync` and `rm` the gate reads no option grammar: every word counts, each option value (after `=`, and each tail of a combined short flag such as `-vtDIR`) and each match of a glob on disk, and a word that is one of these files, or a folder that holds one (or the run's `engineering-loop.md` or `.production-key`), is refused as writing it, as is a glob whose literal start can reach one and a file name among the words put in a folder among them. A copy (`cp`, `ln`, `install`, or `rsync` with no `--remove…` or `--del…` option) only reads a file that a plain operand before the last names, so copying a state file out stays silent; copying a folder that holds one, in or out, and any file into such a folder, is refused. The run's files are looked up where the loop keeps them (`project/` and each `NNN-*/` folder), never by walking a folder, so a large `.git` hides nothing. Brace words are expanded as bash expands them (`{a,b}` lists and `{1..3}` sequences, nested) before they are judged, a word a substitution builds (`$(...)` or a backtick) counts from its literal start as a glob does, and a glob or a built word is matched against every run the person's settings know, so `rm -rf ~/code/*` above both repos is refused from either repo. By design, linking or copying a folder that holds a run's files is refused even when it only reads them (`ln -s <project folder> repo/specs-link`, `cp -r <project folder> <backup folder>`), and so is copying out a file whose source holds `$(...)`, because the gate loses the operands after it. The gate does not see these, and only the driver's hash record catches a changed `status.json`, `status.md` or project `tests-lock.json`: a program other than the six (`find -delete` or `-exec`, `xargs`, `unlink`, `shred`, `rmdir`, `tar -C … -x`, `unzip -d`, git's `checkout -- .` and `clean` run in the specs repo, a `perl` unlink); a symbolic-link member of an archive that points into the plugin, then a member written through it (`tar -x` is judged by its target folder, not by what the archive holds; unmeasured); the same writes started in the specs repo (a spec folder, the project folder or the specs root), not in the production repo: the rule reads the runs of the repo the command starts in, so `rm -rf .run` there is not refused and only `keep_run_log.py --remove-run` refuses to delete a log that is not yet kept; a substitution that builds the whole folder (`cp x $(echo <project folder>)/`); and an alias made by `ln`. The hook matcher sends Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit calls, so a file-tool write to those files, to the driver's hash record and to a specs repo's `engineering-loop.md` and `.production-key` (on a loop branch; the setup skill writes the settings file on the default branch), to the person's saved links (`repos.json` in the loop home) and to a new spec folder whose number another folder has is refused by the same check, and any other file is passed unread (the gate checks the path, not the content); The gate matches the names by case, with trailing dots and spaces dropped, and through a symbolic link or an existing hard link; it does not match an 8.3 short name, and it does not see an alias being created. A tool the hook matcher (an owner-only file) does not name is not seen, nor is the path of a tool it names other than Write, Edit, MultiEdit and NotebookEdit. A write the gate did not see is caught only by the second layer: the driver's hash record of `status.json`, `status.md` and the project `tests-lock.json` (recorded from `start`, absent or not) ("changed outside the driver"); that record covers only those three files. Within one driver run it compares them with the hashes it holds in memory, so a rewritten or deleted record stops it too; at `resume` a missing record, a lower total or another approval in `status.json` stops it. The record lives in the loop home, which the person's own programs (an item's tests included) can write: one that rewrites the files, the record and its anchors together between two runs is not caught. The project branch is not locked: the driver parks an item whose own commit is already on it, keeps any other range it did not deliver in `status.json` under `outside`, and the final record names that range until a person has read it; the run is not stopped. A process an item leaves behind under the driver (`setsid` and a fork chain included) is ended with its step on Linux: the driver is the child subreaper and kills what is under it and the groups those were in until nothing has lived for half a second, and stops for a person after 10 seconds; on Windows a job object ends it, best effort; on macOS it survives. A process started outside the driver's tree (`at`, `cron`, `systemd-run`, a service) is not seen on any platform, and a process stuck in the kernel (state D) ends the step as unsettled, which the final record names. The driver re-runs itself, and starts its Python children, with `-S -s -E -B` and no bytecode cache, so a planted `.pyc`, a user-site `usercustomize` module or `.pth` file and `PYTHON*` variables are not read; the interpreter you start it with reads them once first, a writable standard library is not covered, and the in-session hook (started by Claude Code from the owner-only `claude-hooks.json`) gets only the variables, which reaching it is unmeasured. It also refuses a shell write to the driver's own hash record (`*.state.json` in the loop home's `project-run/` folder). A person accepts a hand edit with `project_run.py accept --repo <repo>`.
- In a known production repo it knows the repo by its saved link, not by git settings an agent could change: a renamed
  origin, a new url beside the old pushurl, or a new top from `core.worktree` keeps the repo known, and while git's top is
  not the folder the repo's `.git` sits in it refuses every call until a person unsets `core.worktree` (a linked worktree
  or a submodule is not read as moved). On a loop or project branch, or a detached HEAD, where item sessions work,
  it refuses a git remote command that adds, renames, removes or re-points a remote (add, rename, remove, rm,
  set-url) and a git config write of `remote.*.url`, `remote.*.pushurl`, `url.*.insteadOf`, `url.*.pushInsteadOf`,
  `remote.pushDefault`, `branch.*.remote`, `branch.*.pushRemote`, `include.path`, `includeIf.*.path`,
  `core.worktree`, a section of these, or `--edit` (`edit`), and of a setting whose value is a command git runs later
  (`core.sshCommand`, `core.fsmonitor`, `core.pager`, `core.editor`, `core.askPass`, `core.gitProxy`,
  `sequence.editor`, `diff.external`, `diff.*.textconv`, `diff.*.command`, `merge.*.driver`, `credential.helper`,
  `credential.*.helper`, `filter.*.clean`, `filter.*.smudge`, `filter.*.process`, `gpg.program`, `gpg.*.program`,
  `gpg.ssh.defaultKeyCommand`, `core.alternateRefsCommand`, `mergetool.*.cmd`, `difftool.*.cmd`,
  `sendemail.sendmailcmd`, `browser.*.cmd`, `pager.*`, `remote.*.uploadpack`, `remote.*.receivepack`,
  `uploadpack.packObjectsHook`, `protocol.*.allow`) (also `--global` and `--system`; git writes the last
  `--file` or `-f` it is given, and a `--file` that resolves to the global, XDG or system config, `~` read with
  `HOME`, is read as `--global` or `--system`; any other file passes); on another branch a person changes them. It refuses a file-tool or shell write, and an inline
  program's write (as above), to the repo's `.git/config`, `config.worktree` and `.claude/settings.json` or
  `.claude/settings.local.json` (of a linked worktree's top and of the main top) on every branch, and to a file in its
  hooks folder or the `core.hooksPath` folder where item sessions work; other files under `.git/` and `.claude/`
  pass; the `core.hooksPath` folder is guarded wherever it points: its value is asked of git (`git config --get
  --path core.hooksPath`), so a comment, an include or a global setting reads as git reads it, `~` is expanded with
  `HOME` (then the profile folder on Windows), as git does, and a relative path is read against the top.
  A file-tool path is read without a Windows device prefix in either slash form (`\\?\`, `//?/`, `\\.\`, `//./`,
  and `\\?\UNC\` as a share), and a path on another drive or mount is outside the repo; a file-tool call the gate
  fails on while judging is refused, in any folder. From any folder, known repo or not, a command whose words
  reach the plugin the gate runs from (its folder with symbolic links resolved: an installed copy under the plugin
  cache, or a checkout) is refused: a word that resolves to the folder, a path under it or exactly a folder above it
  counts as a write, for any program that does not only read (the read-only list, `find` without an action that
  writes or runs, git's reads are in SECURITY.md, and an `awk` whose single-quoted program holds no `>` but `>=`, no
  `|` but `||`, no `system` and no `@`, with no option but `-F`, `-v` and `--`, whose redirects the line names, called
  by its bare name with nothing before it, in a line with no `PATH`, `alias`, `eval`, `source`, `.`, `hash`, `enable`
  or `shopt` and no other mention of `awk`; best effort: the words are read, not awk's grammar), and so do the words of a command piped into `xargs` or
  `parallel` running a writer. An interpreter or shell reads its script, a copy reads its sources, tar counts the
  folder it extracts into (`-C dir`, `-Cdir`, `--directory=dir`, any unique prefix of a long option, a bundle such as
  `-xvC dir`, and the cwd when there is no `-C`) and the archive it writes, a copy's or move's destination above the folder counts only
  when what it copies would land on the way (`cp -rT`, `x/.`, a source of that name), and `/` counts only for
  removers. An inline program's quoted literal that reaches the folder counts beside a write or remove call, with
  `${CLAUDE_SKILL_DIR}` and `${CLAUDE_PLUGIN_ROOT}` filled from the hook's environment as the shell fills them. The
  arguments after a `sh|bash|dash|zsh|ksh -c` script are put in the script where it uses them (`$1`..`$9`, `${N}`,
  `"$@"`, `$@`, `$*`, `$0` where the script reads it) and the result is judged as any command, so an argument is the
  word it becomes (an argument with a `"`, or a `"x$@"` word, is read as the script it cannot model): a copy's source only reads, its destination and a redirect target (`>`, `>>`, `>|`) write. A script
  it cannot model (`shift`, `set --`, `$#`, `${@:2}`, `${1:-x}`, `eval`, a function, a loop over the arguments, a
  variable set from one) is read as: every argument is an argument of each writer the script names (a copy, `tee`, a
  remover, an interpreter, a redirect to a positional). Both hold in any folder, known repo or not (best effort: a
  script that builds the argument's name, or rereads it through a variable it sets, is not seen). A git
  `checkout`, `restore`, `reset`, `stash`, `clean`, `merge`, `pull` and the like in a repo inside or holding the
  folder is refused, unless every pathspec lands elsewhere (a `:/` or `:(top)` pathspec counts from the repo top,
  a `:!` one only excludes, a list with no path selects all, and `--pathspec-from-file` is read, or refused when it
  cannot be). A Windows device prefix (`\\?\`, `//?/`, `\\.\`) and a name's case or trailing dots are read as the
  file system reads them. The exception for work on the plugin's own source holds only
  in its source checkout, off an item branch. Another folder that is
  only named `plugins/engineering-loop` is not guarded. Limits: a path built at run time (`$(echo <plugin>)`,
  `/proc/self/cwd` from inside it), a folder that arrives on stdin (`xargs -I{} env -C {} ...`) and a program's own
  writes are not seen; the driver's plugin pin is the backstop. The `core.worktree` refusal applies only to a repo saved by its
  own link, not to one a saved default names.
  Limits: the interpreter check refuses a command whose write goes elsewhere when it also quotes a guarded path
  (split the command); it does not see a path built at run time (`chr()`, implicit string concatenation, `os.chdir`
  then a relative open, `exec` of decoded text) or a launcher it does not read (`npx`, `uv run`, `python3 -m`,
  `php -r`, `awk`, `tclsh`, `find -exec sh -c`). `*.proxy` is not in the list of settings that run a command and is
  not refused by this rule. A fetch, pull, push or ls-remote given `-c` of a setting that reaches the remote
  through a program (`core.sshCommand`, `core.gitProxy`, `core.askPass`, `remote.*.uploadpack`,
  `remote.*.receivepack`, `protocol.*.allow`, a credential helper) is refused in a known repo.
  While the saved links (`repos.json`) cannot be read, a write to a file named like the loop's state is refused by its
  name, since the gate cannot tell whose it is.
  A reader of the plugin's own files is no longer one when the line gives its name another meaning (a function, an
  alias, `hash`, or anything but absolute folders in front of `$PATH`); git given a program to run is not one, nor is
  awk that hands a `-v` value on. Still not seen: a sourced file may redefine a reader; `git diff --output=FILE` or
  `git log --output=FILE` writes the file; `rg --pre` and `sort --compress-program` run a program on it; a remover
  inside a here-document that a shell reads; paths piped to awk's `system()`; a name or a command built from a
  variable.

### gh lookups, branches, pushes and commits

- It asks gh about a pull request only by a bare number or a URL of the folder's own origin, and `-R` (or `GH_REPO`, when there is no `-R`) only as
  `OWNER/NAME`; a branch name, another host or any other text from the command is never sent to gh, so a merge or base
  change it names that way is refused as one it cannot tie to a branch. Name the pull request by its number.
- In a known production repo it refuses to rewrite, move or delete a loop branch (`git branch -f|-m|-M|-d|-D`,
  `checkout -B`, `switch -C`, `symbolic-ref`, `update-ref`, a fetch into it, a push to it from any other branch, a
  push that deletes it, `git worktree add -b|-B` naming one, and a branch `-m` with one name, which renames the
  branch checked out), and to move the default branch locally (a branch `-f|-m|-M|-c|-C` onto it, also with
  `--force` beside `--move` or `--copy`, a branch `-d|-D` of it, `checkout -B`, `switch -C` or `worktree add -B`
  naming it, a `symbolic-ref` of it, an `update-ref` of it, or of `HEAD` while it or a loop branch is checked
  out). A ref is read as git expands it in a push, fetch and pull: `heads/main` and `refs/heads/main` are `main`.
  A fetch or pull with `--refmap` is refused, since the map names where fetched branches are written. A push to the default branch is refused from any
  branch, also when it names no refspec: `remote.<name>.push`, a mirror, `push.default=matching` and `-c` or
  environment settings are read, `git send-pack` is judged as a push, and `git config` of `remote.*.push`,
  `remote.*.mirror` and `push.default` is refused. On a loop branch it refuses `git reset`,
  `git restore --source` and `git checkout <rev> -- <paths>` unless the rev is HEAD or behind it (`git merge-base
  --is-ancestor`); a rev that names no commit is refused. It also refuses `gh alias set|import|delete` and
  `gh config set`, which change what later commands mean. Agents never delete a loop branch: a person does.
- In a known production repo it refuses a `git push` (and `git send-pack`) that forces or deletes, from any checked-out
  branch: `-f` (also in a bundle such as `-fu`), `--force`, `--force-with-lease[=...]`, `--force-if-includes`,
  `--mirror`, `--prune`, `--delete` or `-d`, an abbreviation of these long options, a refspec with a leading `+`, and a
  refspec with an empty source (`:branch`). With no refspec on the command it reads `remote.<name>.push` and
  `remote.<name>.mirror` as the push would (a boolean key set with no value reads as true), from the command's `-c`
  options and from the repo's, user's and system's git config, and refuses a `+` or `:branch` refspec or a mirror
  there; a git alias that pushes with one of these is read like the push. Tags are not judged apart: `--tags` and
  `--follow-tags` pass, and `+refs/tags/x` and `:refs/tags/x` are refused like any other refspec.
- Every word of a git command that pushes (`push`, `send-pack` or `http-push`), including git's own options before the
  subcommand, in a known production repo, on every branch, must be plain literal text: after the shell's quote
  removal, letters, digits and `- _ . / : @ = + , %` (and `~` or `^` anywhere but first). Text in single quotes is
  literal, and so is text in double quotes that holds no `$`, backtick or backslash (`-o 'two words'`,
  `"feature/a b"`); a word with anything else outside quotes (`$`, a backtick, braces, `*`, `?`, `[`, `]`, `!`, a
  backslash, a leading `~`, an unclosed quote) is refused as "a word the gate cannot read; write the push out
  literally". So `git push origin "$BRANCH"` and `HEAD@{1}` are refused on every branch, by design. Git's own options
  before the subcommand get the same check only where they can make git push or run a program: when the subcommand is
  a push, an alias or not a built-in, or a `-c` key is `alias.*`, `remote.*`, `url.*`, `push.*`, `branch.*.remote`,
  `core.pager`, `core.editor`, `core.sshCommand`, `core.hooksPath`, `core.fsmonitor`, `diff.external`,
  `sequence.editor` or `*.helper`, or `--config-env` is used; a `-c` of `user.name="A B"` before a commit, or of
  `core.pager='less -R'` before a log, passes. Only the value of `-C`, a folder, may be any path. The force and delete checks above then read only
  literal words.
- Any `-c` setting, of any key, whose value (quotes removed, so `pu"sh"` reads `push`) holds `push`, `send-pack` or
  `http-push` as a word is refused as a git option that runs a push; a value whose first non-space character is `!`
  (a shell command) is judged as a command, like `sh -c`; `--config-env` is refused, since its value comes from the
  environment. The quoted command of git's `rebase -x|--exec`, `bisect run`, `submodule foreach`,
  `filter-branch --*-filter`, `difftool` and `mergetool -x|--extcmd`, and of `watch` and `parallel`, is judged as a
  command. A push that `xargs` or `parallel` runs, or git with no subcommand written out there, is refused, since
  its words come from stdin.
- A backslash-newline is joined as the shell joins it, except in single quotes, `$'...'` and a comment. The gate does
  not know every place the shell ends a comment (inside `$(...)` in double quotes, for one), so a command with a
  backslash-newline is read twice, joined and with the line broken after a `#` that starts a word, and refused if
  either reading is.
- It does not see: `--exec-path=<folder>` before a push (it needs a planted program), a force configured in a file
  the command changes before it runs, a server-side force or delete other than the `gh api` writes named below (a
  repository setting, a ruleset), and a push run by a script or
  program it cannot read. The wrappers it reads, each with its options read as its own getopt reads them (a bundle,
  an abbreviation, a value attached or apart), are `sudo`, `su`, `env`, `command`, `builtin`, `exec`, `time`,
  `nohup`, `nice`, `ionice`, `setsid`, `stdbuf`, `chrt`, `taskset`, `timeout`, `flock`, `script` and `watch`. A
  command string they run (`su -c` and the words after `su ... --`, `script -c`, `flock -c`, `watch`'s words) is read
  as a whole shell command, like `sh -c`; `env -S` is read as words, as env splits it; `env -C`, `env --chdir`,
  `sudo -D` and `sudo --chdir` move the folder the command is judged in: the command is read as `cd <folder> && <its
  words>`, each word quoted again, so a space, a quote or a backslash reads as written; a word that holds `$`, a
  backtick, a glob or a brace (which the shell expanded before the wrapper ran) is refused unread when the folder the
  command runs from, or a folder its words name (the wrapper's, a `git -C`, `--git-dir`, `--work-tree` or `cd`), is
  a known repo. From any folder, for any other program (`unshare`, `runuser`, `setpriv`, `prlimit`, `chroot`,
  `nsenter`, `systemd-run`, `strace` and the like) the words from the first `git` (or a path ending in `/git`) are
  judged as a git command, aliases and all, in the folder its own `-C` names (and in the folder `unshare -w|--wd`,
  `nsenter -w<dir>|--wd=<dir>` or `systemd-run --working-directory` sets; `nsenter -w` alone, the target's own
  folder, is refused unread where the loop judges), the words from the first wrapper it
  reads (`env`, `sudo`, `nice`, ...) as a command again, so the folder that wrapper sets is kept through any number
  of layers (`unshare -r strace -f env -C <repo> git push`), and the words from the first shell
  (`sh`, `bash`, `dash`, `zsh`, `ksh`, `busybox sh`) as a shell command, so `cd <elsewhere> && unshare git -C <repo> push`
  is judged in `<repo>`; a word that is not plain literal text (`$(which git)`, a backtick, `$VAR`) followed by
  `push`, `send-pack` or `http-push` is refused unread where the same folders are known (so is
  `make -j$(nproc) push`). A
  program that only takes its words as data (`echo`, `printf`, `grep`, `cat` and the like) passes. `parallel`'s
  arguments after `:::` are judged as the shell commands it runs. A shell that runs a script file (`bash file.sh`,
  `sh < file.sh`) is not read beyond what the gate reads of scripts, and a program that runs git another way
  (`ssh-agent`, a program's own code) hides a push from
  it. A shell function body (`function f { ...; }` or `f() { ...; }`) and each `$(...)` or backtick in a heredoc whose
  delimiter is not quoted are read as commands, as bash runs them. A push inside an `eval` built at run time and a
  quoting shape the tokenizer cannot read (`"$(echo "it's")"`, `$'a\'b'`) are refused as unreadable on every branch of
  a known production repo, not read elsewhere. An option of git's own before the subcommand that is not one git has,
  an option of `git push`, `fetch`, `pull` or `ls-remote` that is not one git has (or abbreviates more than one), and
  a wrapper option, `timeout` duration, `taskset` mask or `chrt` priority it cannot read are refused there too; a
  bundle (`-uo`), an abbreviation (`--push-opt`), a repository beside `--repo` (the operand wins, as in git) and a
  `--no-` option after its positive form (the last one wins) are read as git reads them. `su -l` and `su -` are read
  as if their command ran here, though it starts in the user's home: a `cd` there could reach the repo. Any
  `NAME=value` before a git command, also through `env`, is refused except `GIT_TERMINAL_PROMPT`, `LANG`, `LC_*` and `TZ`
  (a name with no slash or `..` in it, a time zone's slash aside), `TERM`, `NO_COLOR`, `GIT_AUTHOR_*` and
  `GIT_COMMITTER_*` (`NAME`, `EMAIL`, `DATE`), `GIT_TRACE*` and `GIT_CURL_VERBOSE` set to `0`, `1`, `2`, `true`, `false`,
  `yes`, `no`, `on`, `off` or nothing (a trace given a file name writes to that file, so it is refused),
  `GIT_LFS_SKIP_SMUDGE` set to `0`, `1`, `true` or `false` (git-lfs then leaves the pointer files), an editor or pager
  variable (`GIT_EDITOR`, `GIT_SEQUENCE_EDITOR`, `GIT_PAGER`, `PAGER`, `EDITOR`, `VISUAL`) set to `true`, `:`, `cat` or
  nothing, which runs no program (`GIT_EDITOR=true git commit` passes), `GIT_NO_LAZY_FETCH=1` and an empty
  `GIT_ALLOW_PROTOCOL` before a git command that only reads (no `--output`, `--ext-diff`, `--textconv`, `--filters` or
  `grep -O`), and `HOME`, `XDG_CONFIG_HOME` or
  `GIT_CONFIG_GLOBAL` on a `git config --global`, which the gate judges by the file it names. Any other name is
  refused, whatever it is (`FOO=1 git status` too), in any folder: the gate does not sort harmless names from those that
  move the repo or run a program.
- In a known production repo it refuses a push whose address the command itself moves: `-c remote.<name>.url` or
  `pushurl`, `url.<base>.insteadOf` or `pushInsteadOf`, `remote.pushDefault` or a branch's push remote that sends it
  to an address none of the repo's remotes has, and a `git config` of those keys or a git remote add, set-url or
  rename earlier in the same command. It refuses `git send-pack` and git's `http-push` there when they name an
  address: they push to the address they name, never to a remote by name.
- The commit rules judge what the commit holds. A plain `git commit` (and the git pre-commit hook, which runs against
  the index git will commit) reads the index: a staged edit of a locked test is refused though the work tree was put
  back, and an unstaged edit does not refuse a commit that leaves it out. `-a`, `-i`, `-o`, a path, `--amend`, an
  option the gate does not know, and a command line that stages first (`git add`, `rm`, `apply`, `checkout`, ...) read
  the work tree, as before; best effort: a program the line runs that stages (a script) is not seen.
- Commits brought onto a loop branch by `cherry-pick`, `merge`, `am` or `rebase` are judged only by the tree check at
  commit time. The binding check is verification on the exact commit, then the pull request and merge gate, and a
  person's merge (Q9). Commits made on main, `project/*` or a detached HEAD are never judged by the loop's rules;
  in an item session a commit on the default branch is refused and its secret files and `--no-verify` are checked.

### gh writes

- Where the loop works (a loop-linked repo, a loop or project branch, an item session, the loop's home; a folder it
  knows nothing of is left alone, so the plugin installed account-wide takes no pull request or issue write from an
  agent's other repos), because no agent reviews, comments on, closes or reopens a pull request, it refuses exactly
  these gh writes, each with a message that says a person does it. An approval (`gh pr review --approve`, an API review
  with `event=APPROVE`) is refused in every folder:
  - `gh pr review` in every form (`--comment`, `--request-changes`, `--approve` or `-a`, or none; `--approve=<value>` is
    an approval for every value except the six false spellings of Go's ParseBool: 0, f, F, FALSE, false, False), a `gh api` write to
    `pulls/*/reviews` or `reviews/*/events` whatever its body, and a GraphQL `addPullRequestReview` or
    `submitPullRequestReview`;
  - `gh pr close`, `gh pr reopen`, `gh pr comment` and `gh issue comment`;
  - `gh pr ready` (also `--undo`), `gh pr lock`, `gh pr unlock` and `gh pr update-branch`;
  - `gh issue close`, `reopen`, `edit`, `delete`, `lock`, `unlock`, `transfer`, `pin`, `unpin` and `create`;
  - `gh pr edit` with any option other than `--title`/`-t`, `--body`/`-b`, `--body-file`/`-F` and `-R`/`--repo` (so
    `--base`, `--add-reviewer`, labels, assignees and milestones are refused; ship step 4 updates the body and
    passes);
  - a `gh api` call whose method is POST, PUT, PATCH or DELETE (`-X`, `--method`, or `-f`/`-F`/`--input`, which gh
    reads as POST) to `repos/O/R/pulls...`, `issues...` (issue and pull request comments included), `comments...`,
    `git/refs...`, `labels...`, `milestones...` or `merges`, replies to a review comment included. Two writes keep their own rules: opening a pull
    request (`POST pulls`) and a merge (`PUT pulls/N/merge`). One write passes, as `gh pr edit` of the title or body
    does: `PATCH repos/O/R/pulls/N` (no query string, no sub-path) whose every field is `title` or `body`, given with
    `-f`/`-F`/`--field`/`--raw-field`. A `--input` body, any other field (state, base, draft, `body[]`), a PATCH with
    no field, and a `-F body=@file` the gate cannot read are refused;
  - a GraphQL `addComment`, `closePullRequest`, `reopenPullRequest`, `closeIssue`, `reopenIssue`,
    `updateIssueComment`, `deleteIssueComment`, `addPullRequestReviewComment`, `addPullRequestReviewThreadReply`,
    `minimizeComment`, `deleteIssue`, `transferIssue`, `markPullRequestReadyForReview`, `updatePullRequestBranch`,
    `lockLockable`, `unlockLockable`, `createIssue`, `updateIssue`, `pinIssue`, `unpinIssue`, `createLabel`,
    `updateLabel`, `deleteLabel`, `addLabelsToLabelable`, `removeLabelsFromLabelable`, `createMilestone`,
    `updateMilestone` or `deleteMilestone`; and, so that a name missing from that list is not a gap, every other
    GraphQL mutation: the gate reads each mutation's root fields (strings and comments left out, an alias, a name, a
    variable list or a directive passed over) and, where the loop judges (a linked repo, a loop or project branch; a folder it knows nothing of is left
    alone), refuses any but `createPullRequest`, a fragment spread at the root
    included, a document whose string does not close included. The loop makes no mutation, so the list of allowed
    root fields has one entry. A `createPullRequest` is judged as `POST pulls` is (the rules for opening a pull
    request); its `headRefName` and `baseRefName` must each be written out as a string in the document, and one given
    by a variable or an `input: $x` object is refused unread.

  Reading passes: `gh pr view` (with `--comments`), `gh pr list`, `gh pr checks`, `gh issue list` and `view`, `gh run`,
  `gh api` as a GET, `gh pr create` (judged by its own rules), and `gh pr edit` of the title or body. Not refused,
  and so not covered: other gh writes such as `gh label`, `gh repo` (except what "What leaves the machine" names and
  `gh repo create --source <specs repo>`, which adds the remote and may push, and is refused as a remote added by hand
  is), `gh workflow disable`, `gh variable set`, `gh repo sync --force`, and a `gh api` write to an endpoint not listed above, among them `rulesets`
  (the modern branch-protection control), `code-scanning`, `dependabot` and `secret-scanning` alerts (dismissing one is
  owner-only in the org's rules), `PATCH repos/<o>/<r>` (`allow_auto_merge`), `hooks`, `keys`,
  `collaborators`, `actions/permissions`, `deployments`, `git/tags` and `commits/<sha>/comments`; making a tag and
  pushing one are not refused either. Only a person holds those back. No skill or script of the loop makes any of the refused calls,
  so none has an exception; a test lists the loop's own gh calls and each passes.
- The Monitor tool runs a shell command, so the gate reads a Monitor call's `command` as it reads a Bash command: a
  command refused through Bash is refused through Monitor with the same words. A Monitor call that opens a WebSocket
  (a `ws` object and no `command`) runs no shell and passes; one with neither is refused unread. The hook matcher in
  `hooks/claude-hooks.json` names `Monitor`, so Claude Code sends these calls to the gate; a tool the matcher does not
  name is never judged (see "A tool the hook does not see").
- A gh command is judged against the production repo it names (`-R`, a pull request URL or a `repos/OWNER/NAME` path),
  whatever folder it runs from, when the loop knows that repo. In a known repo it refuses any GraphQL merge, a
  non-GET `gh api` write to `statuses/`, `check-runs` or `check-suites`, and resolving a review thread. `gh api` paths
  are read after percent-decoding, without a host or trailing slash, GraphQL at `graphql` or `/graphql`, and the last
  `-X` or `--method` wins. `gh api`'s words are read once, as gh's flag parser reads them (`-X PUT`, `-XPUT`,
  `-X=PUT`, `--method=PUT`, a bundle such as `-iXPUT`, `-F key=v`, `-Fkey=v`, `--field=key=v`, `--input=file`),
  and every rule reads that one form; `repositories/<id>` (GitHub's numeric alias of `repos/OWNER/NAME`) is read as
  `repos/_/<id>`, so every rule that judges `repos/OWNER/NAME` judges it, a force-update of the default branch, a
  contents write and an issue comment included; a `-F key=@file` takes the file's text, as gh does, and `{owner}`, `{repo}`
  and `{branch}` in the endpoint and in `-F` values are filled as gh fills them (from `GH_REPO` or origin, and the
  branch checked out); one the gate cannot fill counts as a value it cannot read. A GraphQL call, or a write
  to an endpoint these rules judge, whose `--input` or `@file` the gate cannot read now (stdin, a missing file, or a
  file named earlier in the same command, which may write it first) is refused unread where the loop judges, as is
  a call whose method (`-X "$M"`), GraphQL text (`-f query="$Q"`) or, when the method is not GET, endpoint (`"$EP"`) is
  a variable or a substitution: the three words that decide which rule applies. A `$name` in a GraphQL document that
  the document declares (`query($o: String!) ...`) is its own variable and passes, and so does a variable in the
  endpoint of a GET or in a `-f` value (`gh api repos/$O/$R/pulls`). In a
  known repo a `gh api` write that rewrites branches on the remote is refused: a `git/refs` PATCH with `force=true`
  (any branch), `branches/<b>/rename`, a DELETE of `branches/<b>/protection`, a repo PATCH that sets
  `default_branch`, and `merge-upstream` into the default branch.

### What leaves the machine

Refused where the loop works, because it cannot be taken back; elsewhere nothing changes. Best effort, as every text
rule here is: it reads the command as written.

- **gh.** Making a repository public (`repo create --public`, `--visibility public` or a visibility it cannot read,
  the same through the API, and `POST user/repos` or `orgs/O/repos` that does not say private); `gist create` and
  `edit`; `secret set` and `delete`; `release create`, `edit`, `upload`, `delete` and `delete-asset`; `workflow run`
  and the dispatch endpoints; `auth token` and `auth status --show-token`; and a pull request body, API field or API
  body read from a secret-named file (`secret_files.json`). `create release` under `Allowed without asking` in the
  settings file lets `create`, `edit` and `upload` pass; a delete stays a person's.
- **Publishing a package.** `npm`, `pnpm`, `yarn` (also `yarn npm`), `bun`, `poetry`, `uv`, `cargo`, `flit` and `hatch`
  `publish`, `twine upload`, `gem push` and `dotnet nuget push`, `python -m` before one of them included; `--dry-run`
  passes, and so does all of it under `publish package` in the settings.
- **Sending a secret-named file.** `curl` (`-d`, `--data*`, `--json`, `-F`, `-T`), `wget --post-file` and
  `--body-file`, `scp` and `rsync` to another machine, and HTTPie's `@file`, when the file, or what a pipe or `<` feeds
  their standard input, has a name in `secret_files.json`. To `localhost`, `127.0.0.1` or `[::1]` it passes.
- **Switching controls off.** `claude plugin` install, uninstall, remove, enable, disable and update, the same for its
  marketplaces, `claude mcp` add and remove, and `claude config` set. Listing and validating pass. So is a write, by a
  file tool or the shell, to the person's own `~/.claude/settings.json`, `settings.local.json` or `~/.claude.json`.
- **Writing on a code host through MCP.** The program refuses a merge, review, push, file change, branch update,
  public or deleted repository and workflow run made through an MCP tool, by the tool's name. It sees such a call only
  where the hook's matcher names these tools, as the shipped `hooks/claude-hooks.json` does for Claude Code; a tool of
  another name is not seen.
- **Installing a package nothing names.** On a `loop/` branch with a plan: `npm`, `pnpm`, `yarn` and `bun` add or install with a name, `pip`, `pipx`,
  `uv`, `poetry`, `cargo`, `go get` and `install`, `gem install` and `composer require`, when the name or address stands
  neither in backticks in the plan of this branch (a task or the forecast) nor in a manifest of the repository. A
  local folder or archive, an install from a manifest and an upgrade of pip, setuptools, wheel or npm pass. The same is
  asked of a run-once runner (`npx`, `npm exec`, `pnpm dlx`, `yarn dlx`, `bunx`, `uvx`, `uv tool run`, `pipx run`),
  which also passes for a tool the repository has: in `node_modules/.bin`, in a lockfile, or named in `package.json` or
  a `Makefile`. In a lean run (no plan) the person's own words name a package too, as plain words, and so does the
  tool the settings' test or lint command runs; the lead's points do not. The refusal says to tell the person.
  Not covered: system packages (`apt-get`, `brew`), and a name an agent writes into a manifest or script
  first (the finished diff's new-dependency check still sees a manifest).

Where the line is for secrets: reading one (`cat`, `printenv`, a script) stays as free as it was, because any program
can read and a rule on spellings would stop honest work and little else. What is refused is a named way out of the
machine. Not covered: a secret read into a variable or another file and then sent under that name, an archive of a
folder that holds one, a program's own upload code, `nc`, `ssh host < file`, `docker push`, `mvn deploy`, and a
publish behind `npm run` or `make`.

### Secret files, git hooks and the check calls

- The secret-file rule also covers the untracked files a `git add -A`, `--all`, `.` or a folder in the same command
  stages, and runs over every commit being pushed, opened or merged, not only at commit. `verify_record.py ci` runs
  it over the commits the verified head adds.
- Git hooks, which a person may install (`loop_gate.py git-hooks install`), judge what is actually committed, merged
  and pushed, by any program. A hook runs the gate with the first of `python3` and `python` that starts (a name on
  `PATH` that cannot run Python, such as the Windows Store alias, is skipped); with none, it says so;
  on a loop or project branch it then refuses the commit, and off one it lets the commit through. The hook names the
  gate script by an absolute path, and a plugin update or move that changes that path makes it missing: the hook then
  says to run `git-hooks install` again, refuses on a `loop/*` or `project/*` branch (hook version 4) and lets other
  branches through; a reinstall from the plugin's current folder writes the new path. A hook written before version 4
  fails open there until it is installed again (`git-hooks status` says so). `--no-verify`, deleting them and setting another hooks
  path get round them, so none of
  these is ever done, and a hook file or `core.hooksPath` is changed only by a person.
- Code the gate does not read, listed so it is not mistaken for covered: a write to `.husky/`, `.githooks/` or
  `.pre-commit-config.yaml` (it runs at commit once a person has set the hooks path), to `.git/info/attributes` and, with
  a file tool, to `.git/objects/info/alternates` (a shell write of that file is refused). A program named `GIT` is not
  git to the gate; on a case-insensitive file system or on Windows it runs git (unmeasured there; `git.exe` is read as
  git), so `GIT push -f` is not refused there.
- The `check` calls, which you run every time, and the person who merges a `pr-only` pull request.

What the gate does not do: it is a check in this session, on this machine. Nothing on GitHub enforces the
verification record yet: that is why a person's merge is the control (`merge-policy.md`).

## The bar for a new refusal

A refusal is a gate rule or a blocking check. One that fires on correct work costs more than the mistake it stops, so a
proposal to add one (from a `retro` row or anywhere else) must:
- name the wrong action it stops, in one line;
- add, in its plan item, one case where it fires and one near-identical correct case that passes. For a gate rule the
  place for both is the differential corpus under `tests/gate_differential`;
- name its class, by the EL-G1 record's definitions: A, a security boundary (it must hold when the agent is wrong,
  steered by text it read, or disagrees); B, an honest-mistake guard (a cooperating agent's process, format, scope or
  hygiene slip); C, bookkeeping that refuses nothing, a duplicate of another layer, or dead. A B or C proposal is
  instruction text, not code;
- for B, bring the measured compliance number that shows the instruction alone fails, not a guess;
- for A, say why a check of state outside the session (a run step, a git hook, CI, a server setting, the OS) cannot do
  it, before any command-reading code is added.

No new command-spelling parser is added to the pre-tool gate: a boundary goes outside the session.

A proposal that cannot name a near-identical correct case is not ready: it is not built, and the `retro` skill says so.

## Limit: `check pr` and a close review that was never begun

`pr_findings` (in the close review script; the `check pr` rule for a standalone run's close security review) is silent for a head
with no close review begun, no witness in the loop's home and no trace in the run folder. This is not closed on
purpose: the ship skill runs `check pr` at step 3, before the close review of step 5, so the gate cannot tell that
first call from the last one at step 6, and refusing at step 3 would stop every run (decision of the orchestrator,
2026-12-17: refuse only where the flow requires it; it cannot be told apart reliably here). A review that was begun and
not returned, or a trace of one without its begin, is refused. The ship skill's step 6 rerun of `check pr` is the
agent's to make; no script enforces that it ran the review. The gate's close-review test pins the pass.

## Limit: a command the hook cannot judge in time

The hook has 40 s to judge. Where the loop judges, a command it could not finish is refused. Elsewhere it passes, after
the cheap checks: a person's step still goes to the prompt, and git or gh on an unlinked `loop/` branch is still
refused; what a sourced script itself runs is then not judged. A pattern that matches too many names, or takes more than
5 s to list, is judged as the folder in front of its first star. A `cd` to a pattern that cannot be listed in time is a
command the hook could not finish. At 50 s a timer writes a refusal and ends the process, in any repository. It cannot
act while one call holds the interpreter (a long regular expression), before the hook has started, or while the process
gets no time, and a client that stops the hook then may run the command.
