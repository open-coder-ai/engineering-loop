# Getting started

Three routes. A dry run is the safest. Install first: [Installation](installation.md). Linux is supported; macOS is untested. The loop's tests pass on native Windows; a person's real run there is still missing. For now use WSL for real work.
Strict mode needs Linux.

| Route | Command | Touches your repo |
| --- | --- | --- |
| One small task | `/engineering-loop:run <request or #issue>` | A `loop/` branch and a pull request |
| Dry run | `/engineering-loop:dry-run` | No |
| A whole project (experimental) | `/engineering-loop:idea-to-pr`, then `/engineering-loop:project-lead` | A project branch, then one pull request |

## Quick start

The whole story is in the [quick start](quick-start.md): what you are asked and when, each Allow prompt, and Windows. The commands, in short. In a terminal:

```
claude plugin marketplace add open-coder-ai/engineering-loop
claude plugin install engineering-loop@engineering-loop
```

In Claude Code's message box, not in the terminal:

```
/plugin marketplace add open-coder-ai/engineering-loop
/plugin install engineering-loop@engineering-loop
```

Then, in Claude Code, in your project's folder:

```
/engineering-loop:run make slugify join words with hyphens
```

To update, in a terminal, then restart Claude Code:

```
claude plugin marketplace update engineering-loop
claude plugin update engineering-loop@engineering-loop
```

To remove, in a terminal:

```
claude plugin uninstall engineering-loop@engineering-loop
```

For bigger work, a whole project:

```
/engineering-loop:idea-to-pr add CSV export to the reports page
```

The first start sets itself up: it checks the machine, asks one message of questions and makes what the loop needs, all
or nothing. Before it, you can see what the machine needs (each line a pass or the one fix):

```
python3 <plugin-folder>/scripts/onboard.py doctor
```

## Which agents get a hook

Claude Code is the only agent with a tested pre-action hook (`plugins/engineering-loop/hooks/claude-hooks.json`), which
stops a command the loop's gate refuses before it runs; hook files for Copilot, Cursor, Codex, OpenCode, Factory Droid,
Kimi Code and Gemini CLI sit in the same folder, written from each vendor's documentation (`hooks/AGENTS-HOOKS.md` names
the source) and run in no agent yet, so there the same rules are checked only after the fact: at commit and push where a
person installed the loop's git hooks, and when the skills call `loop_gate.py check pr` and `check merge`; no CI job
runs them.
You can add one for the verify record yourself: [Run the verify record as a required check](verify-record-check.md).

## Two ways to start

A direct run needs no intake and no approval; `--full` takes the full path. The table says what each way has.

| | Direct run: `/engineering-loop:run <request or #issue>` | Project flow: `/engineering-loop:idea-to-pr`, then `/engineering-loop:project-lead` |
| --- | --- | --- |
| Spec with its independent critic agent | With `--full` | Yes, for each item |
| The loop's gate (tests locked, spec first, verified before merge) | With `--full`. Without: nothing is published unless the program's checks are of this exact tree | Yes, and again on a fresh checkout when the run step accepts an item |
| Verify against the exact commit | With `--full` | Yes, for each item |
| A person merges | Yes, the pull request | Yes, the one final pull request |
| Interactive intake (brief, design, stack, rules, backlog) | No: you give one idea or issue | Yes |
| Approval hashed over every reviewed file | No | Yes (`approval.json`) |
| Guard scan run by the run step at merge | No | Yes, on every commit of each item (report-only unless the preflight says enforce) |
| Close security review of the whole diff, after the last push | With `--full`: once, and it stops nothing by itself (see below). Without: a second reader, unless only documents and new tests changed | No: an item opens no pull request |

Neither way merges for you.

## 1. One small task

In your project's folder, with nothing set up first:

```
/engineering-loop:run make slugify join words with hyphens
/engineering-loop:run #42
```

1. **One line: who builds.** In Claude Code a small, clear task goes to the small model, the rest to the middle one.
2. **It builds.** No brief to approve.
3. **A program checks.** The old tests as they stood before; a new test red without the change and green with it.
   A second model reads the change against your request, unless it only adds documents or new tests.
4. **The end.** Each sentence of your request as *done, shown by* a test, *not shown* or *not done*.
5. **A pull request** on a `loop/<name>` branch. The loop watches CI. You merge.

While it runs you can change your wish ("not this, but that"), drop the run ("forget it"), or say "no commit", "no
push" or "no pull request". [What it does not do](limits.md).

The first start asks you once to set up (your test command, the git hooks, where the specs go). It installs nothing
else for you. Only you merge; the loop never merges into your default branch.

### The full path

`--full` (or asking for the full path in your first message) runs spec, plan, build, verify and ship, each with its own
agents. Independent sub-agents critique the spec and plan, write tests before code, review each task and verify every
requirement against the exact commit. Its first setup asks more: the model of each of the four groups, the budget,
Chock guardrails, the git hooks and, when the folder is not a git repository, `git init`.

Two things are good to know. The verifier's table is sealed into `verify.md`'s stamp line
(`verify_record.py seal`) and any later edit to a row is refused, so a record written before the seal existed is
refused until a fresh verifier agent has verified again and the record is sealed. And on the full path, after the last push a close
security reviewer agent reads the whole diff in its own session and its findings go in the pull request body.
`close_review.py check` names each blocking finding still open; nothing in the gate or in `check pr` stops the hand
over on one, so read them before you merge. A person accepts a finding with `close_review.py accept-finding`, which
the app asks you to allow at its prompt.

Each stage also runs alone (`/engineering-loop:spec`, `:plan`, `:build`, `:verify`, `:ship`). `--no-questions`
makes a run ask nothing; its assumptions are listed at the top of the spec.

For a folder that is not a git repository there is a best-effort folder mode: `loop_paths.py set --folder <folder>`
records it and prints what it does not do; `--specs-folder <folder>` is required and names the folder that holds the loop's own state files. It finds a change to your files only when a snapshot is
compared, never when it is written. In that folder, and only there, the session hook also refuses a write to the loop's own state files there
(approval.json, tests-lock.json and the like) and a delete of the folder that holds them; every guard that needs git is
absent. Its snapshot store proves nothing unless you keep the anchor (`folder_backend.py --state <dir> head`, the form
`set --folder` prints) somewhere the
writer of the folder cannot write. The scripts have folder forms and ship writes a handoff folder for you to read
and apply; `/engineering-loop:setup` offers it for a folder that is not a git
repository (git init is its recommended answer). If you choose folder mode it only records it and stops: the specs
repo, the settings file and the git hooks are not set up for a plain folder yet. The scripted project driver has a folder form too.

### Folder mode: what is and is not guarded

Folder mode runs the stages on a plain production folder and a plain specs folder, with no git. The scripted project driver (`project_run.py`) has folder forms of its steps, and the hand-run stage skills (spec, plan, build, verify, ship) carry their own folder-mode paragraphs. Each folder-mode cell below was checked against the code at fc8de57, and folder mode has only been run in the tests, never in a real client. The word for it is "staging copy".

| Guard | Git mode | Folder mode |
| --- | --- | --- |
| Changes outside the loop | A commit no driver delivered parks the item (`project_run.foreign_since`) | **Found at the next check.** A hand edit to the staging copy is recorded in `status.json` `outside`, parks the next delivery, and stops `finish` ("staging was changed outside the driver"). `project_run.py accept` takes it in. A change made and undone between two checks is not seen (`project_run_outside.record_outside`). |
| The record of what the loop did | git's own commit history | **Kept** in a snapshot log that whoever can write the folder may be able to rewrite. It proves nothing unless the person keeps the anchor the loop prints (`folder_backend.py head`). `loop_paths.py folder-check` with no `--anchor` exits 2, and a wrong anchor is refused (`loop_paths.check_folder`). |
| The driver's own history entries | Told apart from other commits by the ranges the driver recorded (`project_run.foreign_since`) | **Found at the next check** for an entry with another label, when a catch-up is claimed (`project_run_outside.foreign_since`). A person who writes an entry by hand with the driver's label is not caught. |
| Where each feature started | The item's base commit is recorded in `status.json` | **Found at the next check**, and only against the anchor: a catch-up looks for chain entries after the base in `status.json`. A log rewritten with its base edited to match is seen only by `folder-check` with the anchor. |
| What was delivered | The item's commits, with their authors and history | **Kept** as a snapshot the loop took at delivery (label `delivery`). It has no author, no per-commit history and no per-commit scan. |
| Locked tests | The lock is committed and checked against git history | **Found at the next check** by file content: each snapshot's copy of the lock is read and every locked file is compared with its hash (`check_tests_locked_snapshot.folder_history`). A lock written by hand and snapshotted with the label "tests lock" passes. |
| Two features changing the same file | A delivery onto a branch that moved parks the item ("project branch moved") | **Found at the next check.** The second delivery finds a path both sides changed and parks (`project_folder.apply`, result "moved"). Its catch-up starts from the staging copy with its earlier work laid over it, except files both changed, which it redoes (`project_run_folder.catch_up_copy`). |
| Pull requests, merge rules, `auto` merges | A pull request, merged by a person; `Item merges: auto` is accepted | **Not available.** `Item merges: auto` is refused at preflight (`folder_context.check_merges`). |
| CI | The repo's CI checks the pull request | **Not available.** The loop runs the test commands itself on a copy of the tree, and the record says "Local run, not CI" (`project_verify_folder.LOCAL_RUN`). |
| Who changed what | The commit author, in git's log | **Not available.** A snapshot's log entry holds its number, files, label and time, not an author (`folder_backend.do_snapshot`). |
| Guard scan of commits | The guard scan runs on each item's tip before its merge (`project_run.py`) | **Not available** as a scan of each delivery. `ship` scrubs the handoff diff for secret-named files and secret-shaped added values (`ship_folder.scrub`). The gate's folder check (`gate_snapshot.check_snapshot`) reads file types and unreadable files, never bytes. |
| Off-machine copy | The git remote | **Not available.** The snapshot store stays in the state folder that `loop_paths.py set --folder` prints. |
| Final delivery | A pull request a person merges | **Not available** as a pull request. Each delivery swaps the staging copy for the new tree (`project_folder.delivery_snapshot`). `ship` writes a handoff folder under the specs folder (`ship_folder.write`) for a person to read and apply by hand. |
| Budget, time, stop file, approvals, plugin pin | The driver's checks before each item | **Same as git mode** for sessions the driver starts (`project_step_claim.claimed`; `project_run_folder.deliver` checks the plugin). |
| Approvals | The approval's file hashes, checked before each item | **Kept.** The hash check stays (`check_backlog.py verify-approval`), but anyone who can write the specs folder can rewrite an approval and its files together. |

## 2. Try a dry run

```
/engineering-loop:dry-run
```

It is a real run of the real loop on a small built-in use case, in a sandbox on your machine. The only remote is a
bare repository on disk, so nothing is pushed to a git host and no pull request is opened. At the end
`dry_run.py report` prints `dry run: pass` or `dry run: fail`. After a pass the skill runs `dry_run.py clean` to remove the
sandbox, unless you gave the slash command `--keep`; a failed sandbox is kept. `--case project-three-items` runs a
three-item project instead, `--case feature-overlap` a split of two features that change the same file, and
`--case project-guarded` the three-feature split with the guard scan in enforce mode;
`--layout 2` builds any case on the layout-2 folder (features in splits), and is not yet the default.

What it shows: an agent can follow the skills end to end in your tool, and the scripts and the gate work there.
What it does not show: anything about GitHub (pull requests, CI, branch protection) or about a real project's size.

## 3. Run a whole project

Project mode is the loop's main use: one approval, then a run through a backlog that a lead agent leads and the items run unattended.

1. **Intake.** `/engineering-loop:idea-to-pr <idea or path to your documents>` asks which split the work belongs to
   (the default name is `release-N`) and talks with you. It writes a split folder in the specs repo,
   `[project]/[split]/`: brief, rules, decisions, preflight and human checks (plus a UX design when the project has
   screens), and one `feature.md` for each feature, with its goal, its `Must` lines and its `After` order. A feature
   that builds a screen is handed that screen's part of the design. After the stack, it asks once whether two or more
   features build, call or read the same data entity or interface: "no" writes nothing; otherwise it writes
   `contracts.md` (and a machine-readable file in `contracts/` if you have one) with an example of each contract's input,
   output and errors, and a `Contracts:` line in each feature that builds or uses one
   ([intake step 4a](../plugins/engineering-loop/skills/idea-to-pr/SKILL.md), [template](../plugins/engineering-loop/skills/rules/templates/project-contracts.md)).
   A run reads only the contracts its feature names (`skills/rules/project-mode.md`, "Contracts"); with no `contracts.md` nothing changes. It asks for the requirements first, the design
   second (when there are screens) and the stack and where it runs after that. `check_backlog.py check` refuses a missing
   document, a near-miss `Guard scan` line, the unsafe files or mocks in `design/` and `checks/`, and for a split a malformed `amendments.md`;
   `approve` also refuses an empty document, a missing budget or time limit, a command that is not allowed, a
   feature name the layout does not accept and a goal no feature names. The format (feature size, coverage, order,
   IDs, `After` order, `Runs on` and the like) is read by agents in fresh sessions, at most two rounds: the backlog
   challenger agent, the design reviewer agent when there are screens and the runs-on reviewer agent when
   `decisions.md` has a `## Runs on` section. The scripts do not refuse on what they find. A project folder from
   before splits (`[project]/project/`, items `W001`) still runs; new intake writes splits.
2. **Approve, yourself.** Read the split and each feature file. The session then runs
   `check_backlog.py approve <split folder> --features <a,b> --by <name>`, and the app asks you at its permission
   prompt: your Allow is your approval, Deny stops it. A feature you do not name is not approved; approve a later
   one with `approve <split folder>/<feature> --by <name>`. The plugin's hook asks for that one call (in the default, acceptEdits, auto and
   plan modes; it denies the call in a mode with no prompt) and the script runs only after your Allow. The approval
   records the sha256 of every file you reviewed, so any later edit needs a new approval. The session commits the
   split's and each feature's `approval.json` and the settings file, by file. You can instead run the same command in your own terminal and
   tell the session.
3. **Preflight.** The session runs `check_backlog.py verify-approval` (for the split and each approved feature) and
   `preflight.py check`, and reports each
   `fail`; it starts nothing until every check passes. Preflight does not fix anything; each `fail` says what you
   must do.
4. **The lead agent.** `/engineering-loop:project-lead` makes your session the project's lead. It runs, from the
   production repo, `project_step.py start --split <split>` (cuts `project/<split>` from your default branch; it runs
   no feature) and `tip` (checks the suite on the branch), then `run --feature <feature>` for each ready feature (every
   feature in its `After` line merged), as a background command with the longest time limit its tool allows. You
   name the feature; the lead never picks one for you:

   ```
   python <plugin>/scripts/project_step.py run --feature csv-export
   ```

   (A project folder from before splits takes `run --item W001`, one item at a time.)

   Each `run` makes its checks, starts one fresh headless session for the feature (which runs the single-feature loop
   on its own `loop/<feature>` branch), checks the result and delivers a passing feature to the project branch by
   fast-forward, with no pull request and no change to your default branch. The lead reads each exit and, with you, decides which feature runs next; the gate refuses the other ways to move the project branch that it can read (its limits are in
   [SECURITY.md](../SECURITY.md)). If a background command ends
   before its step does, the lead runs `project_step.py resume`, which carries on from `status.json`, then `tip`, and
   goes on with the remaining items. You can also run any step in your own terminal.
5. **Stops.** A step stops by itself (exit 1, and it names the stop) at the project budget, after a set number of
   failed or parked items in a row, when the branch is red after one repair item, and on a stall; `project_run.py
   stop` asks the project to stop after the current item. The lead tells you which stop it was. A feature parked on a
   change to its locked tests needs you: the lead runs `project_run.py unpark --feature <feature>` (`--item <W00N>` in
   a folder from before splits) and you approve it at
   the prompt, which accepts that item's committed tests lock; then it runs `resume` and the item again. Any other
   stop the lead reports to you to settle, and it runs `finish` only when you say so.
6. **Finish.** `project_step.py finish`, run by the lead, writes `project-verify.md` in the split folder and closes the
   split (a person's `project_step.py reopen` takes runs again); a sub-agent's finish report names the
   pull request command. The record lists, as facts for you and refusing nothing, each package the features added
   and each lint, formatter, type-check, coverage or test-runner setting they changed. A fresh sub-agent that ran no item judges the rows the record leaves to the final session. The lead
   opens and merges nothing. You read the record, fill it in, and open and merge the one pull request. The gate
   refuses that pull request without a current record.

Your steps are four: approve the folder at the prompt, lift a park on a tests lock at the prompt, Allow a new
project's first push at the prompt, and open and merge the final pull request.
More exist only for a fault or an amendment (`accept`, `amend`, `amend --cancel`, `resume --lift-stop`, `resume --approval`,
`clear-session`, `reopen`, `ship`); `docs/reference.md` lists each.

A new project first needs a one-time setup by you, before those steps: the production repo on its remote with the
default branch pushed, the specs repo with a remote it can push to, a CI workflow that runs on pull requests into the
default branch (the session reads the workflow files and tells you; `preflight.py` asks GitHub about required checks), and the commands in `preflight.md` passing on origin's default branch. Intake checks these with
`preflight.py repo` before it writes the backlog, so you approve the folder once; it reads the default branch from the
remote itself, and fixes nothing. For a new repository the session drafts the bootstrap (the CI workflow, the test
folders and one passing test) and plans the items on top of it; you commit it and push the default branch, which
the gate lets only a person do.

A feature that needs a person (an ambiguous requirement, a guardrail refusal only you can clear) is parked, not
guessed. A feature that depends on a failed one is blocked.

## What has been run

[docs/runs.json](runs.json) lists 28 live dry runs of the built-in `project-three-items` case, 12 led by the driver
(2026-11-24 to 2026-12-02) and 16 led by an agent (2026-12-04 to 2026-12-12): 8 ended pass, 19 ended fail and 1 has no
report. The best agent-led run, on 2026-12-04 (Claude Code 2.1.336, Linux, led by a lead agent), merged all three items
and passed 29 of 29 report checks; the lead's own wall clock was 19 min 57 s, which leaves out the item sessions, and
its tokens are unmeasured. Four ran on 2026-12-11 in a cloud session; three merged none and the fourth merged one: the first had no user-scope plugin install, so its item
sessions did not find the run skill; the second had one, its sessions loaded the skills, and its items parked at the commit gate;
the third had one and the gate fix, no commit was refused, and one item still ended failed at the driver's merge check;
the fourth had every fix in, merged one item of three, and parked another when the project branch moved during the run. Six more ran on 2026-12-12 with every fix in: the first merged none (a reviewer agent's call to a plugin script was refused by the gate), the second merged one, and the last four did no work, because the item checkouts are shared between sandboxes and the gate refused each item session's first command for a changed remote. Three more ran after each sandbox got its own loop home and the gate stopped refusing a plugin script: two merged all three items and passed all 28 checks, and the third merged two when its lead was stopped at the cost cap. That is one small case in a sandbox, not an average and not a real repository. The first six runs are
in [Live project dry runs](dry-runs.md).

## Next

[Concepts](concepts.md), [Reference](reference.md), and the plugin README for every setting.
