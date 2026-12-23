# Branches, pushes and commits

Part of the gate's text. The index by refusal is `gate-layers.md`.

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
  the command changes before it runs, a server-side force or delete other than the `gh api` writes named in `gate-gh.md` (a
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
  `yes`, `no`, `on`, `off` or nothing (a trace given a file name writes to that file, so it is refused), an editor or pager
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
