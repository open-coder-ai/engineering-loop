# Architecture

The loop is instructions, agent files and small Python scripts. There is no server and nothing to run in the
background: in project mode a lead agent in your own session runs one script step at a time. For terms, see [Concepts](concepts.md).

![From an idea to one pull request: the stages in order, and every loop with its limit. You give an idea or your own documents. Intake runs with you in your own session: requirements (the brief), then the design when the product has screens (screens, flows and mocks you open in a browser), then the stack and where it runs, then the rules, the feature files (layout 1: the backlog) and the preflight; a challenger attacks the folder, with at most 2 fix rounds. You approve at the app's permission prompt when your session runs the approval (or in your own terminal); the folder is hashed and an edit needs a new approval. Preflight runs, then a lead agent in your session leads the project: it decides which item runs next (in layout 1 one at a time; in a split, ready features may run beside each other), reads each exit and talks to you, and the gate refuses it moving the project branch itself. It stops and waits for you on a reached budget, several failed or parked items in a row, a red project branch after a repair item, or your stop. For each item it calls a step script, project_step.py run, which checks first, starts the item's own fresh session, judges it from git and alone merges it. Each item then runs unattended: spec (critic, at most 2 rounds), plan (challenger, at most 2 rounds), build task by task (at most 3 rounds each task) and verify (a fail goes back to plan, then build; at most 2 verify cycles). An item can end parked or failed; you lift a tests-lock park at the prompt, and the others go on. The run step's guard scan and merge check follow, then it delivers the item by fast-forward onto the project branch, and its exit goes back to the lead agent. With no item left a final record is written and one pull request is opened; only a person merges it. Your steps are four: approve the folder, lift a park, Allow a new project's first push, and open and merge the one pull request; the gate refuses an agent's push to the default branch, except a new project's first push, which a person Allows, so a person's merge is how the work reaches it. Each box carries a round badge for who does the work: a person icon for a human, a robot-head icon for an agent (a model session) or a terminal-prompt icon for a script (no model), as the legend names; the intake steps carry a human and an agent badge, the lead agent an agent badge, the run step a script badge, and the stop, parked, pull request and merge boxes the human badge.](assets/overview.svg)

## The whole flow in detail

The project figure, in three parts: intake with you, an approved plan, one run of the loop for each item, and one pull request that a person merges.

### From an idea to your approval

![The whole flow, part 1 of 3, from an idea to your approval: intake with you in three steps (the idea; a design with mocks when there are screens; the stack and where it runs with the rules, the feature files (layout 1: the backlog) and the preflight), with a challenger that attacks the folder and writes nothing, at most 2 fix rounds, then your approval at the prompt, which hashes every file you reviewed](assets/project-loop.svg)

### One fresh session for each item

![The whole flow, part 2 of 3: after the preflight, a lead agent in your own session runs start, decides which item runs next (in layout 1 one at a time; in a split, ready features may run beside each other), calls its run step and reads its exit, and the gate refuses when it moves the project branch itself; it stops and waits for you on a reached budget, several failed or parked items, a red branch, your stop or a changed status file. The run step, project_step.py run, checks the stop request, the approval, the budget, the Stop-after streak, the dependencies and that the project branch tip has been checked green, launches one run of the loop for the item in its own fresh session with its limits, each item handed only its own screens, then makes the merge check on a fresh checkout with a guard scan and alone delivers the item by fast-forward, one delivery at a time; a parked item waits for you to lift a tests-lock park at the prompt](assets/project-loop-item.svg)

### One pull request

![The whole flow, part 3 of 3: with no item left the lead runs finish, which checks every merged commit and writes the final record; a fresh agent judges the rows left to it and you fill in what only a person can check; finish prints the command for one pull request and opens nothing, and a person opens and merges it. The gate refuses a push to the default branch](assets/project-loop-finish.svg)

## Inside one item

One run of the loop on the full path. `/engineering-loop:run --full` can also be started on its own, without a project, and then ends in a verified pull request. Without `--full` a run takes the shorter path instead: one builder, a program's checks and, unless only documents and new tests changed, one reader.

![Inside one item: one run of the loop](assets/engineering-loop.svg)

## Where the guardrails connect

The loop's guardrails are scripts and hashes, not instructions to the model: the gate refuses a wrong call before it runs, and the run step checks every item from outside its session. The hook reads Bash commands and every path key a Write, Edit, MultiEdit or NotebookEdit call carries; a PowerShell call is refused unread where the loop judges commits; what it does not see is listed in [SECURITY.md](../SECURITY.md).

![Where the loop's guardrails connect, and what each one protects. An agent's calls, the lead's in your session or an item's in its own fresh session (Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit, with every path they carry), pass a pre-tool hook that, when python runs the gate, fails closed on every branch of a known production repo and refuses a PowerShell call unread there (with no python, only a loop branch refuses), then the gate, which refuses changed locked tests, code without a spec, loop files in your repo, secret-named files, writes to the loop's state files, a project branch moved by an agent's call, a push to the default branch, a force push or delete, a pull request for a project item, a pull request or merge with no current record, git --no-verify, gh pr review --approve, and a changed approval hash; an allowed call runs, a refused one returns to the agent with the reason. The run step, project_step.py run, checks, launches and merges one item, and sets the item session's permission mode and limits, which Claude Code enforces: in auto mode (recommended) a classifier decides and the gate still applies; in strict mode (experimental) a call no allow rule covers is denied (the session's list adds to the person's own Claude Code allow rules, which still apply). The run step itself checks the approval hash, the tests lock, a hash record of the status files (a change between steps stops the project), a merge check on a fresh checkout, a guard scan of every commit (report mode records findings; enforce mode parks the item on a blocker or a scan that did not run) and the final gate. Your steps are four: you approve at the permission prompt, lift a tests-lock park at the prompt, Allow a new project's first push at the prompt, and open and merge the final pull request; you also accept a status change and see fixture markers. Each run step check protects one thing: the approved plan, the tests, the loop's records, the project branch (verified items only, moved by the run step only), secrets and the supply chain, the default branch, and a line on each protected card says that the gate guards it. Documented limits include a tool the hook matcher does not name, a command built at run time, 8.3 short names and secrets that are split or encoded.](assets/guardrails.svg)

The build and verify stages also run the guard scan on a task's diff, advisory only: a `blocking:` row goes to a fix
round and a `non-blocking:` row is only listed. The run step's scan at merge is the enforcement.

## The parts

| Part | Where | What it is |
| --- | --- | --- |
| Skills | `plugins/engineering-loop/skills/<name>/SKILL.md` | One per stage (setup, run, spec, plan, build, verify, ship, retro), plus idea-to-pr, project-lead, import-spec, dry-run, quick and rules. The `rules` skill holds the core rules and section files read on demand |
| Agents | `skills/<stage>/agents/*.md` | Fifteen agent files. `plugin.json` lists them so Claude Code registers them as sub-agents; elsewhere the orchestrator starts a fresh session with the agent's file |
| Scripts | `plugins/engineering-loop/scripts/*.py` | Python, standard library only. They do the exact checks and the repeated sequences; the orchestrator still reads their output and checks for itself |
| Hook | `plugins/engineering-loop/hooks/claude-hooks.json` | Runs `loop_gate.py hook` before Bash, PowerShell, Monitor, Write, Edit, MultiEdit and NotebookEdit tool calls, and a code host's MCP write tools, in Claude Code. A second entry, `project_rules_hook.py`, asks about the repository's own written rules before a Bash, Write, Edit or MultiEdit call; it says nothing on any doubt and never refuses for the gate. The file tools are refused only on paths that guard the loop: its state files, the specs repo's settings, a known repo's git config, hooks and `.claude` settings, the plugin's own files, and another feature's checkout |
| Check packs | `skills/rules/checks/` | One file of checks per area, chosen by `select_checks.py` from `scripts/check_areas.json` |
| Packaging | `tools/build_packaging.py`, `tools/vendors.json` | Generates the other agents' manifests from the Claude Code one and checks they are current |
| Guardrails | `guardrails/` (repo root) | `setup_guardrails.py` and the recommended Chock set; optional, run by a person |
| Guardrail scan | `scripts/guard_scan.py`, `scripts/guard_checks/`, `plugins/engineering-loop/guardrails/packs.json` and `data/` | Scans a git range with the packs in the index and reports what the change adds. One pack, `loop-basics`, report-only in the index. The run step runs it at merge on every commit of an item (`scripts/project_guard.py`, `project_guard_run.py`, `project_guard_text.py`); a person can also run it |

## One run

1. `loop_features.py add --name <feature> --split single` reserves the feature, creates its spec folder in the specs
   repo with a `claim` file, commits and pushes it. The name is confirmed by the person (or recorded as assumed with
   `--no-questions`) and never made unique by a suffix. A layout-1 project still uses `loop_paths.py reserve`, which takes
   the next spec number.
2. The orchestrator cuts `loop/<feature>` (layout 1: `loop/<nnn>-<slug>`) in the production repo.
3. Each stage starts its agents in fresh sessions, saves what they return, runs the scripts, and commits by file:
   records to the specs repo, code and tests to the production repo, one commit per task.
4. Working files go in `.run/` in the spec folder: a run log, progress and handed-over findings. They are never
   committed, and they stay on that machine, so a run cannot be resumed on another.
5. `verify_checkout.py prepare` makes a fresh checkout of the exact commit. The verifier runs there, and
   `verify_record.py stamp` binds the record to the commit, the spec hash and the tests-lock hash, and `seal` binds the
   verifier's results table into that line, so a later row edit is refused.
6. The gate is asked before each commit, pull request and merge. Ship opens the pull request, runs the close-time
   security review (`close_review.py check` names an open blocking row; no gate rule refuses on one yet) and stops.

## One project

Intake writes the project folder; a person approves it; the lead agent leads the rest and a script checks each move.

- The lead agent (the `project-lead` skill, in your session) decides which item runs next, runs one step at a time
  (`project_step.py`: `start`, `tip`, `run --item` or `run --feature`, `resume`, `finish`), reads each exit and talks to you. It writes no
  item's spec, plan, tests or code and never moves the project branch; the gate refuses the other ways to merge, push
  or open a pull request for it that it can read (its limits are in `SECURITY.md`).
- A step reads its commands, budget, time limit and project branch only from `preflight.md`, whose hash is
  checked against `approval.json` before every item. The settings file is not read for them.
- `run --item` (a split: `run --feature`) is one item. Each item is one headless session that the run step starts. The run
  step accepts one result: a single spec folder created during that session whose committed `item.json` names the item,
  plus `result.json`.
- For a `merged` result the run step itself checks the pushed branch tip, the committed verify record, the approval and
  the locked tests, runs the approved test commands on a fresh checkout of the tip, and asks the gate for a merge
  check against the project branch. Only then it fast-forwards, with a plain push.
- Each session runs in its own process group with a time limit and a stall watchdog; at the limit the run step sends
  TERM, waits five seconds, then KILL.
- `tip` runs the suite on the project branch and registers one repair item when it is red. `finish` writes
  `project-verify.md` from git and the suite on the branch tip, and prints the pull request command.
- The driver's own loop, `project_run.py start`, is the older way and not the default (see the plugin README,
  "Project steps").

## What holds, and what does not

| Boundary | Holds because | Does not hold against |
| --- | --- | --- |
| A person approves the project | `approve` hashes every reviewed file; `verify-approval` refuses a differing folder | An agent with write access to the specs repo can rewrite the approval and `preflight.md` together. The final pull request, merged by a person, is the control |
| The gate | It fails closed on a `loop/` branch, in a dry run and in a repo the loop knows; elsewhere it stays silent | A commit made outside the agent; a command built so the gate cannot read it (listed in [`gate-layers.md`](gate-layers.md)); 8.3 short names of state files, an alias made of one, and any tool the hook matcher does not name, which it does not see |
| The loop's state files | The gate refuses an agent's shell or file-tool write to them; a step stops the project if `status.json`, `status.md` or the project `tests-lock.json` changed outside a step | A change the gate does not see is caught only by the steps' hash record, for those three files |
| Item delivery | The run step checks git, the record, the approval and the lock itself, not the agent's word | The commands, goal and rule rows of `project-verify.md` are written by the final session |
| Independence | Maker and checker are never the same session; agents pass files, not conversation | Sub-agents share the session's credentials and network; separate ones are not verified in any agent |
| GitHub | Its own branch protection and CI. The repo carries workflows for CI, CodeQL, OpenSSF Scorecard, a security scan, a sign-off check, stale issues and a manual-only release; every one but the release has a run on GitHub (`gh run list`, 2026-12-10) | The dogfood job runs `verify_record.py ci` on a forged and a genuine fixture (#401); no check on GitHub reads a real project's record; one was built and parked |

## Packaging

The Claude Code manifest is written by hand and is the source. `build_packaging.py` writes the manifests for Cursor,
Codex, Devin, Factory Droid and Kimi Code from it, and `--check` (run in CI) fails when one is stale or when the
version is not the frozen one (once the release phase is open: when a plugin change did not raise it). Copilot, OpenHands and Grok read the Claude Code package as it is.
Antigravity and Goose need a folder built on your machine (`--build`). Which of these were ever installed is in
[Compatibility](compatibility.md).
