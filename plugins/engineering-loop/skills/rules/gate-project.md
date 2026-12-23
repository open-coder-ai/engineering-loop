# The project branch and a step's own records

Part of the gate's text. The index by refusal is `gate-layers.md`.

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
  - a write, delete or move, by a file tool or a shell command (as the state files in `gate-files.md`), of a file git keeps refs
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
  (`project-run/<project>-<tag>.stop`) are refused like the driver's hash record in `gate-files.md` (write, delete, move, a
  delete or move of the folder they are in); `project_run.py stop` writes the stop request in its own process. So is
  `dry-run-sandboxes.json` in the loop's home, the record of the sandboxes a person's own dry-run command made:
  a step takes a dry run's stand-ins only where that record proves the sandbox, and `dry_run.py` writes it in its
  own process. A session driven by hand reads the person's loop home, so the gate and `verify_checkout.py` (not the
  other scripts, which run through `dry_run.py exec`) take a recorded sandbox with no saved link to have its `specs`
  folder. `exec` runs `verify_checkout.py`, `run_in_checkout.py` and `loop_gate.py` with the person's loop home, so
  the checkout `prepare` records is the one the hook and a direct call look up; before any other script, and in
  `report` and `clean`, it copies the sandbox's checkouts from the person's record into the sandbox's (never back:
  a record in the sandbox makes no folder a checkout for the person's home). The gate also reads in a sandbox's own
  home that a run started on the quick path, or that a close review was begun (both only add a rule), but no approval
  and no trigger record, so a hand-driven quick run's pull request is refused. So is `hook-seen.json` (and its lock file), which only the hook writes; and a command that runs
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
