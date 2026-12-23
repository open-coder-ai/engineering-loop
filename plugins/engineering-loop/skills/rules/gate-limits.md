# Limits: what the gate does not stop or see

Part of the gate's text. The index by refusal is `gate-layers.md`.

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
  read. With none of these, both pass in every folder.
- **A git option or setting the gate's tables do not know.** An option newer than its tables (refused only for
  `checkout`, `switch`, `restore`, `branch`, `worktree add` and `rebase`), a setting whose value git runs that is not
  on the settings list. Still holds: the driver's merge check and final gate; the person.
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
