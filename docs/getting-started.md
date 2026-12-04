# Getting started

Three routes, from safest to most work. Install first: [Installation](installation.md). Linux is supported; macOS is
untested; Windows is not supported yet (after the repo goes public), because its test suite and strict mode are not
green there.

| Route | Command | Touches your repo |
| --- | --- | --- |
| Dry run | `/engineering-loop:dry-run` | No |
| One feature | `/engineering-loop:run <idea or #issue>` | A `loop/` branch and a pull request |
| A whole project | `/engineering-loop:idea-to-pr`, then the driver | A project branch, then one pull request |

## Two ways to start

A direct run stays as it is: it needs no intake. The table says what each way has.

| | Direct run: `/engineering-loop:run <idea or #issue>` | Project flow: `/engineering-loop:idea-to-pr`, then the driver |
| --- | --- | --- |
| Spec with its independent critic agent | Yes | Yes, for each item |
| The loop's gate (tests locked, spec first, verified before merge) | Yes | Yes, and again on a fresh checkout when the driver accepts an item |
| Verify against the exact commit | Yes | Yes, for each item |
| A person merges | Yes, the pull request | Yes, the one final pull request |
| Interactive intake (brief, design, stack, rules, backlog) | No: you give one idea or issue | Yes |
| Approval hashed over every reviewed file | No | Yes (`approval.json`) |
| Guard scan run by the driver at merge | No | Yes, on every commit of each item (report-only unless the preflight says enforce) |

Neither way merges for you.

## 1. Try a dry run

```
/engineering-loop:dry-run
```

It is a real run of the real loop on a small built-in use case, in a sandbox on your machine. The only remote is a
bare repository on disk, so nothing is pushed to a git host and no pull request is opened. At the end
`dry_run.py report` prints `dry run: PASS` or `FAIL`. After a pass the skill runs `dry_run.py clean` to remove the
sandbox, unless you gave the slash command `--keep`; a failed sandbox is kept. `--case project-three-items` runs a
three-item project instead.

What it shows: an agent can follow the skills end to end in your tool, and the scripts and the gate work there.
What it does not show: anything about GitHub (pull requests, CI, branch protection) or about a real project's size.

## 2. Run one feature

In your repo, once:

```
/engineering-loop:setup
```

Setup asks where your specs go (a specs repo outside the production repo), detects the toolchain, writes the
settings file there, and looks for Chock at the repo and agent levels. It installs nothing for you.

Then:

```
/engineering-loop:run add CSV export to the reports page
/engineering-loop:run #42
```

The orchestrator agent, your main session, goes spec, plan, build, verify, ship. Independent sub-agents critique
the spec and plan, write tests before code, review each task and verify every requirement against the exact
commit. The run ends at an open, verified pull request. Only you merge it; the loop never merges into your
default branch.

Each stage also runs alone (`/engineering-loop:spec`, `:plan`, `:build`, `:verify`, `:ship`). `--no-questions`
makes a run ask nothing; its assumptions are listed at the top of the spec.

## 3. Run a whole project

Project mode is the loop's main use: one approval, then an unattended run through a backlog.

1. **Intake.** `/engineering-loop:idea-to-pr <idea or path to your documents>` talks with you and writes a project
   folder in the specs repo: brief, rules, decisions, backlog, preflight and human checks (plus a UX design when
   the project has screens; an item that builds a screen is handed that screen's part of the design). It asks for the
   requirements first, the design second (when there are screens) and the stack and where it runs after that.
   `check_backlog.py check` refuses a folder with any fault, and a backlog challenger
   agent attacks it in a fresh session, at most two rounds.
2. **Approve once, yourself.** Read the folder. The session then runs
   `check_backlog.py approve <project folder> --by <name>`, and the app asks you at its permission prompt: your Allow
   is your approval, Deny stops it. The plugin's hook asks for that one call (in the default, acceptEdits, auto and
   plan modes; it denies the call in a mode with no prompt) and the script runs only after your Allow. The approval
   records the sha256 of every file you reviewed, so any later edit needs a new approval. The session commits
   `approval.json` and the settings file, by file. You can instead run the same command in your own terminal and
   tell the session.
3. **Preflight.** The session runs `check_backlog.py verify-approval` and `preflight.py check`, and reports each
   `FAIL`; it starts nothing until every check passes. Preflight does not fix anything; each `FAIL` says what you
   must do.
4. **The driver.** The session runs it from the production repo as a background command, with the longest time
   limit its tool allows:

   ```
   python <plugin>/scripts/project_run.py start
   ```

   It cuts `project/<slug>` from your default branch and starts one fresh headless session per backlog item. Each
   item runs the single-feature loop on its own `loop/` branch. A passing item is delivered to the project branch
   by fast-forward, with no pull request and no change to your default branch. If the background command ends
   before the driver does, the session runs `project_run.py status`, then `resume`, which carries on from
   `status.json` and delivers the remaining items. You can also run `start`, `resume` and `finish` in your own
   terminal.
5. **Stops.** `project_run.py status`, `stop` (after the current item) and `resume`. The driver stops by
   itself at the project budget, after a set number of failed or parked items in a row, when the branch is red
   after one repair run, and on a stall. The session tells you which stop it was. An item parked on a change to its
   locked tests needs you: the session runs `project_run.py unpark --item <W00N>` and you approve it at the
   prompt, which accepts that item's committed tests lock; then the session runs `resume`. Any other stop the
   session reports to you to settle, and it runs `finish` only when you say so.
6. **Finish.** `project_run.py finish`, run by the session, writes `project-verify.md` and prints the
   `gh pr create` command. It opens and merges nothing. You read the record, fill it in, and open and merge the one
   pull request. The gate refuses that pull request without a current record.

Your steps are three: approve the folder at the prompt, lift a park on a tests lock at the prompt, and open and merge
the final pull request.

A new project first needs a one-time setup by you, before those steps: the production repo on its remote with the
default branch pushed, the specs repo with a remote it can push to, a CI workflow that runs on pull requests into the
default branch, and the commands in `preflight.md` passing on origin's default branch. Intake checks these with
`preflight.py repo` before it writes the backlog, so you approve the folder once; it reads the default branch from the
remote itself, and fixes nothing. For a new repository the session drafts the bootstrap (the CI workflow, the test
folders and one passing test) and plans the items on top of it; you commit it and push the default branch, which
the gate lets only a person do.

An item that needs a person (an ambiguous requirement, a guardrail refusal only you can clear) is parked, not
guessed. An item that depends on a failed item is blocked.

## What has been run

The sixth live project dry run (2026-11-26; Claude Code 2.1.332, a development build of the plugin, Windows PowerShell 5.1) merged all
three items of the built-in case on the first attempt, with no command denied to an item session; the driver
reported 1 h 22 min 5 s wall clock. That is one small case in a sandbox, not an average and not a real repository.
The history of all six is in [Live project dry runs](dry-runs.md).

## Next

[Concepts](concepts.md), [Reference](reference.md), and the plugin README for every setting.
