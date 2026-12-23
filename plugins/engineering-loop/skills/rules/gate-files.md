# Writes to state files, git settings and the plugin

Part of the gate's text. The index by refusal is `gate-layers.md`.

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
  file system reads them. When the folder is inside the repo the command runs in
  and that repo is off an item branch, the writes are the plugin's own development and pass. Another folder that is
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
