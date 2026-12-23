# Gate layers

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
shell variable cannot be matched. A way to evade the gate on purpose is recorded in the limit files as a limit, not closed shape by
shape. A narrow strict allow list, or an OS sandbox, is the path to a stronger guarantee; that is a design change,
measured by a strict dry run first.

The verifier's runs through `run_in_checkout.py` run in the verify box on Linux with Landlock (network outside the machine, writes outside the checkout and temp folder, reads of the home folder except listed tool caches, new unix sockets and, from ABI 6, signals to other processes are stopped; `/proc/<pid>/cmdline` and `status` are not, and git's config files are read-only); elsewhere the command runs without it and one line says so; the other places that run approved test commands have no box.

## You were refused

Take your refusal line without `Engineering loop: refused.` and the leading `- `. **Search for a few words only**,
by the first rule that fits:
1. starts `A gh`: its first four words, nothing after (`A gh pr ready`, `A gh issue comment`);
2. starts "git push", "git config" or "git setting": those two words;
3. says `project branch`: `project branch`;
4. has a colon: the label before it (`default-merge`, `specs repo`, `tests locked`);
5. else: its first three words.

Follow the entry; open its file only if that is not enough. A refusal is the answer: never reach the same effect
another way, never `--no-verify`, never remove a hook. "Person" below: say in your report what is needed and stop.

**`the gate cannot read this command`** (also `... is built at run time`, `takes ... from a variable`)
- do: write git and gh out in full, one plain command; run an inner command first and paste its output; commit message
  with `git commit -F - <<'EOF'`; file text with the Write tool. `gate-unread.md`

**"git push ..." / "git with an option the gate cannot read"**
- force, delete, `+ref`: person; make a new commit instead. A word it cannot read (`$BRANCH`): write it literally.
- an address or URL, or settings that move the push: push to a named remote the repo has. `gate-push.md`

**`default-merge:`** / "git push sends ... onto the default branch" / `loop branch and the default branch move only by`
- do: work on the loop branch, open a pull request; a person merges. In an item session stay on the item's branch.
  `gate-push.md`, `gate-hook.md` "Item sessions"

**"A gh pr review", "A gh pr comment", "A gh pr close", "A gh pr reopen", "A gh pr ready", "A gh pr lock",
"A gh pr unlock", "A gh pr update-branch", "A gh pr edit", "A gh issue comment", "A gh issue ...", "A gh api ...",
"gh api writes ...",
"gh pr review --approve", "gh alias ..."**
- do: person. Reading passes; `gh pr edit` of title or body passes; a pull request behind: merge main locally and
  push. A pull request the gate cannot tie to a branch: name it by its number. `gate-gh.md`

**"git ... skips git hooks"**: run it without `--no-verify`, `-n` or `core.hooksPath`.

**"... in an item session"** (git commit --amend, "git ... moves HEAD", difftool, filter-branch, preflight.py
repo): do not; make a new commit on the item's branch, and compare with git's diff. `gate-hook.md`, `gate-records.md`

**`... runs a script later`** (`at`, `batch`), `a wrapper word the gate cannot read`, `runs a git push through a
word`, `loop_gate.py hook is run by the app`, `the Agent hook is run by the app`: drop the wrapper; run the plain
command; never run a hook by hand. `gate-push.md`, `gate-project.md`; `at` and `batch`: `gate-unread.md`

**`the hook's time is used up`** / `the command holds N ... substitutions`: split it into smaller commands.
`gate-unread.md`

**"git setting ... names a command git runs"**, "git config ...", "git -c ...", "VAR=value assignment"
- do: run the command without the setting or the assignment; a setting a person wants is theirs to set. An editor or
  pager set to `true`, `:`, `cat` passes. `gate-hook.md`, list of names; `gate-files.md` for a known repo

**`loop settings:`** / **`loop state:`** / **`driver record:`** / `specs repo: ... is the loop's own state`
- do: never write, move or delete it; the loop's scripts write it. A `loop settings:` line about git words in the
  loop home or `ln`: run the command elsewhere. `gate-files.md`; the same writes started in the specs repo are not
  seen (a limit, not a way)

**`account git config:`**: person (a global write of `user.name` or `user.email` passes). `gate-specs.md`

**`protected record:`**: read the record in a command of its own (`cat`, `ls`); no remover in the same line.
`gate-project.md`

**`tests locked:`**
- do: restore the file. A test changes only in a new `test: [nnn] T[nn] tests: ...` commit, or through
  `check_tests_locked.py lock --reason --approved-by` (the approver is never a code writer), then verify again.
  `gate-push.md`, "The commit rules"

**`secret files:`**: unstage or remove them; a person may commit one. `gate-hook.md`, end

**`commit message line`** / `pull request ... line`: remove the model co-author trailer or agent session link.

**`spec first:`** write spec.md and plan.md first. **`loop files:`** move them to the specs repo
(`loop_paths.py show`). **`verified:`** run the verify stage. **`remote:`** push, or pull, so both match.
**`base:`** fetch; merge the base in (merge commit), verify, push. **`item base:`** the pull request goes into the
project branch, and in project mode an item opens none. `gate-project.md`
**`final pull request:`** commit what the specs repo holds, and use the split's own branch. **"git identity"**: ask
the person to set `user.name` and `user.email`. **`folder mode:`** a person repairs the record it names.

**`item approval:`, `split approval:`, `feature approval:`, `project approval:`**: restore from the specs repo, or
park; only a person approves.

**"specs repo: git commit", "specs repo: git reset", "specs repo: git stash", "specs repo: ... is outside this run's
folder"**, any other **`specs repo:`** / **`feature checkout:`** / **`verify checkout:`** / `a feature session works only in`
- do: stay in your own feature folder and branch; name the files when you add, and commit with `-- <files>`; new
  commit, never amend, reset, stash, clean or a destructive copy. `gate-specs.md`

**`... a project branch (project/*) moves only through`** / a ref file in a git folder / a remote change
- do: run `project_step.py run`; never move it by hand. `gate-project.md`

**`... with ENGINEERING_LOOP_... set in the command`**: run the step without setting it. `gate-project.md`

**`person step:`** / `This is a person's step` / `... is for a person's own terminal` / `Run one person's step`
- do: run that one plain command alone with the Bash tool; the person reads the prompt and chooses Allow. Only the
  plugin's own script counts. "no prompt is assured" (permission mode) or a call the gate cannot send to a prompt:
  person, who switches mode or runs it in their own terminal. Steps: `check_backlog.py approve`, `quick_record.py full`, `loop_features.py ship`,
  `project_step.py reopen`, `loop_gate.py accept-config`, `close_review.py accept-finding`,
  `preflight_accept.py accept-check`, `dry_run.py clean --failed-too`, `onboard.py doctor --fix`,
  `folder_backend.py snapshot`, `specs_remote.py add`, and `project_run.py` `accept`, `amend` (also
  `amend --cancel`), `unpark`, `clear-session`, `resume --lift-stop`, `resume --approval HASH`. `gate-person.md`

**`... changed from ... to ...`** (a git setting), `the gate has read this repo's protected settings before`,
`known loop repo, but git cannot read its settings`: a person accepts or repairs it; run the `accept-config`
command the refusal prints, alone. `gate-limits.md`, "The read-back"

**`quick path:`** record the red test run, keep to the declared files, or stop and ask. `gate-records.md`

**"setting core.bare"**, "git -C with -c", "git -C of a .git folder", "git -C with a $", "git --git-dir, --work-tree",
"git diff, log or show ...", "git network commands with", "git commit -F, --file or --template of a file outside"
- do: drop that option or outside path; name the repo with `-C` and a plain folder; give a commit message with `-m`.

**`... is in the engineering-loop plugin this gate runs from`**: do not write it from a session. `gate-files.md`

**`This repo is on ..., a branch only the loop makes`** / "git cannot read the repo" / `core.worktree is set`
- do: run the repair the refusal names, or person. `gate-hook.md` (`guardrails.md` for a stuck repo)

**`not PowerShell`**: use the Bash tool. **`dry run`**: nothing leaves the sandbox. **`cannot check:`**, `The gate
could not finish`, `could not read the hook input`: not a pass; fix what it names and run again. `gate-hook.md`

**A tool the hook does not see** (and a tool added to the matcher without a path extractor) is not judged: a limit,
not a way. All limits: `gate-limits.md`, `gate-records.md`; each topic file says its own.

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
