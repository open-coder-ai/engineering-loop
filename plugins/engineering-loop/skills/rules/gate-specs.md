# A feature session and the specs repo (layout 2)

Part of the gate's text. The index by refusal is `gate-layers.md`.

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
