# The three layers: the hook, what it reads, the git hooks and the check calls

Part of the gate's text. The index by refusal is `gate-layers.md`.

## The three layers

Read this when a gate call refuses, or when installing git hooks (setup). `loop_gate.py check commit`, `check pr` and
`check merge` are run every time, as the rules say. `check pr` and `check merge` read the checked-out branch and its
upstream; with `--branch loop/[name]` they fetch origin and read `origin/loop/[name]` against the base branch's
remote-tracking ref instead, so the answer does not depend on what the clone has checked out (a failed fetch is exit 2,
a branch origin lacks is refused, every other refusal stands). The gate runs in three layers, and each has a limit:
- In Claude Code the plugin runs the gate as a hook before every Bash, PowerShell, Monitor, Write, Edit, MultiEdit and
  NotebookEdit call, and refuses a shell command that breaks a rule (`git commit`, the other commands that make a
  commit, `gh pr create`, `gh pr merge`, and the writes in `gate-push.md`, `gate-gh.md` and `gate-files.md`). It reads the command's text before it runs, so it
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
  alias definition, `remote.*.push`, `remote.*.mirror` and `push.default`, the remote and command settings in `gate-files.md`,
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
  see" in `gate-limits.md`).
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
- The Monitor tool runs a shell command, so the gate reads a Monitor call's `command` as it reads a Bash command: a
  command refused through Bash is refused through Monitor with the same words. A Monitor call that opens a WebSocket
  (a `ws` object and no `command`) runs no shell and passes; one with neither is refused unread. The hook matcher in
  `hooks/claude-hooks.json` names `Monitor`, so Claude Code sends these calls to the gate; a tool the matcher does not
  name is never judged (see "A tool the hook does not see" in `gate-limits.md`).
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
