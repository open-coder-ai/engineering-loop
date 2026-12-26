# Open Coder Engineering Loop

**From idea to one governed pull request: agents build on one branch under enforced guardrails, and a person merges.**

Ask a coding agent for a change, let a program check what was built, and merge one pull request:

    /engineering-loop:run make slugify join words with hyphens

No brief to approve. It asks once to set up, and later only when something needs your word. In Claude Code a small,
clear task goes to the small model, the rest to the middle one (a session that already runs that model builds
itself); the end says
what is shown by a test and what is not.

For bigger work, `/engineering-loop:idea-to-pr` takes an idea through a plan you approve once to one pull request. Built
for Claude Code; the same skills and agent files are packaged for twelve more agents: Cursor, Copilot, Codex, Devin,
Factory Droid, Kimi Code, OpenHands, Grok, Goose, Antigravity, Gemini CLI and OpenCode (see "Supported agents" for what
has and has not been tested). Which agents get the gate's pre-action hook, and what checks the others: [Getting
started](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/getting-started.md#which-agents-get-a-hook).

## Quick start

Install, then start in your project's folder (the whole story, with what you are asked and each Allow prompt, is in the
[quick start](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/quick-start.md)):

In a terminal:

    claude plugin marketplace add open-coder-ai/engineering-loop
    claude plugin install engineering-loop@engineering-loop

Or, in Claude Code's message box, not in the terminal:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Then, in Claude Code, in your project's folder:

    /engineering-loop:run make slugify join words with hyphens

To update, in a terminal, then restart Claude Code:

    claude plugin marketplace update engineering-loop
    claude plugin update engineering-loop@engineering-loop

To remove, in a terminal:

    claude plugin uninstall engineering-loop@engineering-loop

The first start sets itself up and asks one message of questions (its `onboard.py doctor` command lists what the machine
needs, each line a pass or the one fix). A project starts with its own command:

    /engineering-loop:idea-to-pr add CSV export to the reports page

## Try it first: a dry run

    /engineering-loop:dry-run

A dry run is a real run of the real loop on one small built-in use case, so you can watch every stage before
pointing the loop at a repo of your own.
- **Where:** in a throwaway sandbox on this machine or cloud session: a tiny project, a local specs repo, and a
  bare repository on disk as the only remote. Your current repo is not touched: no file, no branch, no commit.
- **What happens:** your agent writes the spec and the plan, starts the sub-agents, builds, runs the tests and
  the checks, verifies, and stops where the pull request would be opened.
- **What never happens:** nothing is pushed to a git host and no pull request is opened. The loop's gate refuses
  both inside the sandbox. A push is judged by where git itself resolves it, under the `-c` options and
  `GIT_CONFIG_*` variables the command carries, and must land inside the sandbox; a `-c` or environment setting of
  `url.*`, `remote.*`, `include.*`, `includeIf.*`, `core.sshCommand`, `credential.*`, `http.*proxy` or a branch's
  remote, and a `git config --global` or `--system` write, are refused. A guard against mistakes, not a boundary.
- **At the end:** `dry_run.py report` checks the end state line by line and prints `dry run: pass` or `dry run: fail`, and
  the sandbox is removed (pass `--keep` to keep it; a failed dry run is always kept).
- **How long, and how many agent runs:** measured once, on 2026-11-22, in Claude Code 2.1.330 with the orchestrator
  and every sub-agent on Sonnet: one small use case (`--top N` on the word-count fixture), 13 of 13 checks passed,
  10 agent runs against the budget of 80, 2 fix rounds, 1 wrong report caught, and 295,802 tokens reported for the
  sub-agents. That is one run on one small use case, not an average. The orchestrator's own tokens and the
  wall-clock time were not measured.

It shows that an agent can follow the skills end to end in your tool and that the scripts and the gate work there.
It shows nothing about GitHub (pull requests, CI, branch protection, preflight's question to GitHub about required checks) or
about a real project's size.

**The full path (`--full`).** A run without it is shorter: one builder, a program's checks and, unless it only adds
documents or new tests, one reader.

**spec → plan → build → verify → ship**, run by an orchestrator agent (your main session) that starts independent
sub-agents, each in its own fresh session, so no session checks its own work.

There is one orchestrator agent and two levels of loop. The **outer loop** is the `run` skill with `--full`: it takes
the orchestrator agent through the stages in order, and, when a requirement fails, back to plan and then build: at most
2 verify cycles, so a fail returns to plan at most once. Each stage is an **inner loop**, run by that stage's own skill:
start the stage's agents, check what they return yourself, send fixes back, commit. A skill is never an agent; it is the
set of instructions the same orchestrator agent follows at that point, which is also why a stage can be run on its own.

<p><img src="../../docs/assets/overview.svg" alt="From an idea to one pull request: the stages in order, and every loop with its limit. You give an idea or your own documents. Intake runs with you in your own session: requirements (the brief), then the design when the product has screens (screens, flows and mocks you open in a browser), then the stack and where it runs, then the rules, the feature files (layout 1: the backlog) and the preflight; a challenger attacks the folder, with at most 2 fix rounds. You approve at the app's permission prompt when your session runs the approval (or in your own terminal); the folder is hashed and an edit needs a new approval. Preflight runs, then a lead agent in your session leads the project: it decides which item runs next (in layout 1 one at a time; in a split, ready features may run beside each other), reads each exit and talks to you, and the gate refuses it moving the project branch itself. It stops and waits for you on a reached budget, several failed or parked items in a row, a red project branch after a repair item, or your stop. For each item it calls a step script, project_step.py run, which checks first, starts the item's own fresh session, judges it from git and alone merges it. Each item then runs unattended: spec (critic, at most 2 rounds), plan (challenger, at most 2 rounds), build task by task (at most 3 rounds each task) and verify (a fail goes back to plan, then build; at most 2 verify cycles). An item can end parked or failed; you lift a tests-lock park at the prompt, and the others go on. The run step's guard scan and merge check follow, then it delivers the item by fast-forward onto the project branch, and its exit goes back to the lead agent. With no item left a final record is written and a person opens one pull request; only a person merges it. Your steps are four: approve the folder, lift a park, Allow a new project's first push, and open and merge the one pull request; the gate refuses an agent's push to the default branch, except a new project's first push, which a person Allows, so a person's merge is how the work reaches it. Each box carries a round badge for who does the work: a person icon for a human, a robot-head icon for an agent (a model session) or a terminal-prompt icon for a script (no model), as the legend names; the intake steps carry a human and an agent badge, the lead agent an agent badge, the run step a script badge, and the stop, parked, pull request and merge boxes the human badge." width="100%"></p>

The table follows the figure, box by box. Rows 1 to 9 run in your own session (rows 7 and 8 are scripts that session
runs for you, and row 9 is the lead agent running the run step), and rows 10 to 13 run in one fresh session per item that the run step starts.

| # | Box in the figure | Who does it | Command | Agents started, in order | Output |
| --- | --- | --- | --- | --- | --- |
| 1 | You | human | `/engineering-loop:idea-to-pr [idea or documents]` (experimental) | none | your idea or documents; a Spec Kit, OpenSpec or BMAD source can be drafted into the folder by the `import-spec` skill (experimental) |
| 2 | Requirements | human and agent | same session | none | `brief.md`: goals, users, what is not done; feasibility tests in `preflight.md` |
| 3 | Design, only when the product has screens | human and agent | same session | none | `design.md` and one static mock per screen in `design/`, which you open in a browser |
| 4 | Stack and where it runs | human and agent | same session | none | `decisions.md`, each choice with its reason, and its `## Runs on` section |
| 5 | Rules, features or backlog, preflight | human and agent | same session; `check_backlog.py check` | explorer agent, first, for a repo that has code | in the split folder of the specs repo: `brief.md`, `rules.md`, `decisions.md`, `human-checks.md`, `preflight.md`, one `feature.md` per feature, and `contracts.md` only when features share a data entity or an interface (`skills/rules/templates/project-contracts.md`) |
| 6 | Challenger attacks the folder | agent | same session | backlog challenger agent, plus the design reviewer agent when there are screens and the runs-on reviewer agent when `decisions.md` has a `## Runs on` section; at most 2 fix rounds; none writes anything | `.intake/[split]/findings-backlog.md` (and `findings-design.md`, `findings-runs-on.md`) |
| 7 | Approved folder | human and script | `check_backlog.py approve [project]/[split] --features [a,b] --by [name]`: your session runs it and you approve at the app's permission prompt (Allow is your approval, Deny stops it), or you run it in your own terminal; then `check_backlog.py verify-approval` | none | `approval.json` for the split and one for each feature you name: a hash of every file; an edit needs a new approval, and once a run has started, an edit goes through `project_run.py amend` (recorded in `amendments.md`), `approve`, then `resume --approval HASH`, or `amend --cancel` to abandon it |
| 8 | Preflight | script | `preflight.py check [project]`; `project_step.py` runs it again at `start`, `resume` and `finish` | the probe agent (check 11): one headless session in a throwaway clone, asked to run a command the gate refuses, paid and counted like an item session ([budget](#project-steps-project_steppy)); skipped at `finish` and when no agent tool is on PATH | one `pass`, `fail` or `skipped` line per check |
| 9 | Lead agent and run step | agent and script | the `project-lead` skill, in your session: `project_step.py start --split [split]`, `tip`, then `run --feature [feature]` as a background command, and `resume` after a stop or a crash (a project folder from before splits has items `W[nnn]` and `run --item`). A park on a tests lock is lifted by `project_run.py unpark`, which you approve at the prompt; `accept`, `amend`, `amend --cancel`, `resume --lift-stop` and `resume --approval HASH` are your steps too | one fresh session per item; one repair session when the project branch is red | each item judged from git: on a fresh checkout, the gate's merge check, the guard scan and the suite; `status.json`; the lead stops on the budget, a run of failed or parked items, a red branch after a repair, or your stop |
| 10 | Spec | agent | `/engineering-loop:run --feature [feature] --base [project branch] --no-questions`, started by the run step (`--item W[nnn]` for a folder from before splits) | spec critic agent; at most 2 fix rounds | `spec.md` |
| 11 | Plan | agent | same item session; `check_coverage.py` | explorer agent, planner agent, plan reviewer agent, plan challenger agent; at most 2 fix rounds | `plan.md` |
| 12 | Build, task by task | agent | same item session; `check_task.py` after each task, the gate before each commit | small task: builder agent (tests, then code), then reviewer agent. Full task: test author agent, implementer agent, then reviewer agent. The security reviewer agent runs at the same time as the reviewer agent, in its own session, when the security or dependencies area is touched. At most 3 fix rounds per task. With two or more tasks, a reviewer agent on the whole branch at the end | one commit per task |
| 13 | Verify | agent | same item session; `verify_checkout.py`, then `verify_record.py seal` and `check` | verifier agent, fresh each cycle; a fail goes back to plan, then build; at most 2 verify cycles | `verify.md`; then the item's ship step pushes the branch and writes `result.json` for the run step |
| 14 | Project branch | no badge: the run step pushes | none | none | each item by fast-forward, no pull request |
| 15 | Final record | script | `project_step.py finish`, which the lead runs when no item is left | none | `project-verify.md`, each merged commit checked against git, with the packages the items added and the lint, formatter, type-check, coverage or test-runner settings they changed listed as facts for the person who merges; a sub-agent's finish report names the record check and the pull request command |
| 16 | One pull request | human | `gh pr create` as printed, which you run; the gate refuses it without a current record | none | one pull request into the default branch |
| 17 | Default branch | human | you merge | none | the default branch; the gate refuses a push to it, and the repo's own branch protection applies where you set it |

What the figure does not draw:

| Step | Command | Agents started | Output |
| --- | --- | --- | --- |
| Setup (once per repo) | `/engineering-loop:setup` | none | where the specs go, the settings file, guardrails found or offered once |
| A direct run, with no intake | `/engineering-loop:run --full [idea or #issue]`; each stage also runs on its own (`/engineering-loop:spec`, `plan`, `build`, `verify`) | the agents of rows 10 to 13 | one feature through spec, plan, build and verify, then ship |
| Ship, for a direct run | `/engineering-loop:ship` | implementer agent for CI fixes, then a fresh verifier agent; the close security reviewer agent once, after the last push | an open, verified pull request, with the close review's findings listed in its body; a person merges it (see "Merge policy") |
| Retro | `/engineering-loop:retro` | none | findings per agent across recent runs |
| A folder with no git (folder mode, best-effort) | `/engineering-loop:setup` offers it for a folder that is not a git repository (git init is its recommended answer) and asks which folder holds the loop's state files and runs `loop_paths.py set --folder [folder] --specs-folder [specs folder]` (the flag is required); then each script's folder form | the same agents | the scripts find a change when a snapshot is compared, and refuse no change to your own files when it is written (in the `--specs-folder` it names, the session hook does refuse a write to the loop's own state files there and a delete of the folder holding them, as in git mode; every guard that needs git is absent); ship writes a handoff folder for a person to read and apply. Setup only records the choice and stops: the specs repo, the settings file and the git hooks are not set up for a plain folder yet. Single-feature runs only: project mode has no folder form yet |
| Dry run | `/engineering-loop:dry-run` | the same agents, on a built-in use case | a pass or fail report; nothing pushed to a git host, no pull request |

## Two repos: nothing of the loop goes into the production repo
The loop writes to two places and never mixes them.

| Repo | What goes there |
| --- | --- |
| **Production repo**, the one being built | code and tests only, on the branch `loop/[nnn]-[slug]`, then a pull request |
| **Specs repo**: `.engineering-loop/` in the project for small runs, left out by the project's git; `<project>-specs` beside it for the full path; or a folder you name | every spec, plan, verify record and run summary, the tests lock, the reservation `claim` file and the project's settings file. A run's working files (`.run/`) sit in its spec folder on disk and are never committed |

- One specs repo can serve many projects. Each gets a folder named after its production repo:
  `[specs repo]/[project]/engineering-loop.md` for the settings and `[specs repo]/[project]/[nnn]-[slug]/` per spec.
  A project run keeps one folder per split, `[specs repo]/[project]/[split]/`, with its own settings file and a
  folder for each feature, `[split]/[feature]/`.
- Before the first run a card says where things go and asks once. Name another folder there, pass `--specs <folder>`
  to `/engineering-loop:run`, or set `ENGINEERING_LOOP_SPECS`. If you name none, a small run's notes go to
  `.engineering-loop/` in the project and the full path's to `<project>-specs` beside it: no remote, on that machine only. A project of several features needs a specs repo with a remote, outside.
- The link from a production repo to its specs repo is kept in your own folder (`~/.engineering-loop/repos.json`),
  in neither repo.
- The loop commits to the specs repo directly on its default branch as it goes, and pushes. The production repo is
  only ever changed through a pull request.
- On the full path the pull request links to its spec folder; a spec, plan or settings file found in the production repo
  is refused.

## Layout
Each stage is one skill folder holding its own inner loop: the stage's instructions for the orchestrator agent, and
the agents that stage starts.

```
skills/
  run/      SKILL.md                      one request to a pull request; --full runs the stages in order
            agents/ coder-agent.md  reader-agent.md
  rules/    SKILL.md  *.md  templates/  checks/ the core rules every stage loads, section files read on demand
            (models, check-packs, merge-policy, project-mode, guardrails, gate-layers, run-log, findings-format,
            evidence; references/ gate-*.md, read after a refusal), file
            templates and check packs
  setup/    SKILL.md
  spec/     SKILL.md  agents/ spec-critic-agent.md
  plan/     SKILL.md  agents/ explorer-agent.md  planner-agent.md  plan-reviewer-agent.md  plan-challenger-agent.md
  build/    SKILL.md  agents/ test-author-agent.md  implementer-agent.md  builder-agent.md  reviewer-agent.md
                              security-reviewer-agent.md
  verify/   SKILL.md  agents/ verifier-agent.md
  ship/     SKILL.md  agents/ close-security-reviewer-agent.md
                              borrows the implementer agent from build
  retro/    SKILL.md
  idea-to-pr/ SKILL.md  agents/ backlog-challenger-agent.md  design-reviewer-agent.md  runs-on-reviewer-agent.md
  import-spec/ SKILL.md                   experimental: drafts the project files from a Spec Kit, OpenSpec or BMAD spec
  project-lead/ SKILL.md                  leads an approved project from your session through project_step.py
  dry-run/  SKILL.md                      the whole loop on a built-in use case, in a local sandbox
scripts/    loop_paths.py  check_coverage.py  check_sizing.py  check_tests_locked.py  select_checks.py  check_task.py
            verify_record.py  verify_checkout.py  collect_run_summary.py  loop_gate.py  loop_git.py
            dry_run.py  dry_run_cases/    the sandbox for a dry run, and its built-in use cases
            close_review.py  loop_features.py  project_step.py  the close review's stop, a split's features, the lead's steps
            folder_backend.py  loop_folder.py  verify_folder.py  ship_folder.py  keep_run_log.py  folder mode (no git)
hooks/      claude-hooks.json             runs loop_gate.py before each Bash, PowerShell and file-tool call
```
`plugin.json` lists the agent files so Claude Code registers them as sub-agents.

## Check scripts
Checks that are exact are done by a script (Python, standard library only), and the orchestrator agent still reads
the result and does its own check: both, not one instead of the other.

| Script | What it checks | Run in |
| --- | --- | --- |
| `check_coverage.py` | every requirement ID in `spec.md` is in `plan.md`'s coverage table with identical wording; at the verify stage it reads `verify.md` with the same schema as `verify_record.py`. at the plan stage it also checks that each task names a requirement and that no test file has two owners, and refuses a plan the plan reviewer agent has not reviewed (`--seal` binds its `.run/plan-review.json` to the plan's hash); a task a failed verify ordered is not counted in the spec's Size line (`check_fix_tasks.py`: the sealed `verify.md` fails each requirement it names, or it answers a scope finding); its findings refuse the plan | plan, build, verify |
| `check_task.py` | the four checks after a build task in one call: `check_tests_locked.py verify-lock`, `check_sizing.py`, `select_checks.py diff` and `check_tool_configs.py`. One line each (the diff line carries the pack files and the security reviewer answer), the full text only for a check that fails; exit 1 when one fails, 2 when one could not check | build |
| `check_tool_configs.py` | a change to a lint, formatter, type-checker, coverage or test-runner setting (the files, tables, keys and sections in `tool_configs.json`) that the task's sizing block does not list as a declared file: exit 1 naming the file, with "add it to a plan task, or leave it". A new, deleted or renamed listed file counts (a rename is one change; either path declares it); a shared file (`pyproject.toml`, `package.json`, `setup.cfg`, `tox.ini`, `pytest.ini`) counts only in its listed parts, and `.pre-commit-config.yaml` only when a hook is removed. Only a formatting or comment change to a whole-file config (read as TOML, JSON or script text, ini, or lines) passes. A declared entry with a slash, or written `./x` or `/x`, names that path from the repo root; a bare name names that file in any folder; a glob is anchored at the root (`*` stays in one folder, `**` crosses); `*` or `**` alone names no file; case must match unless the declared path does not exist. Only `node_modules` is skipped; a nested config in `docs/`, `examples/` or a fixture folder counts, as the tools read it. An edit or removal of an existing `lint`, `typecheck` or `test` script of `package.json` counts, and a new one counts only when the whole script does nothing (`true`, `:`, `exit 0`, a lone `echo`). Known limits: a regex literal containing `//` in a script config, TOML `1` read as `true`, `#` lines inside a YAML block scalar, a script weakened with `|| true`, and `extends` targets under `node_modules`. Not covered: CI workflow files, `.editorconfig`, a mode-only change. Exit 2 when a changed listed file cannot be read or parsed. The run step runs it over each delivered item too and lists what it finds in the final record, as a fact for the person who merges that refuses nothing | build (inside `check_task.py`); the run step, at delivery |
| `check_sizing.py` | a fact line, not a verdict: the file count a task's sizing block declares and the count its real diff changed (and a note naming changed files the block does not list); the build stage reads it against the block | build |
| `run_trace.py` | one run from its Claude Code transcripts (`summary --item` or `--session`): a line per tool call, repeats, gaps over five minutes, tokens per agent and the last 20 rows, each with its transcript file and line; exit 2 when no transcript is found; output goes through `scrub_content.py` | retro |
| `check_tests_locked.py` | test files unchanged since the tests commit (small task) or since they were handed over (full task). `lock` writes the task's test files, with any fixtures and test runner configuration named, into `tests-lock.json` in the spec folder, which is kept; `record` for a task that is locked already takes the changed files the lock holds and those a red record names; `verify-lock` names every locked file that has changed. Build output (`__pycache__`, `*.pyc`, `node_modules` and the rest of `scripts/build_output.json`) is never locked; `lock --drop` removes a wrong entry only when it is build output, and records it; a wrongly locked real file needs a person. `lock --approved-by person:<name>` is refused while an agent marker is set (the markers `check_backlog.py approve` reads); that checks the environment only, and the record is still a claim that proves nothing. Locally a changed or hand-edited lock that records a reason and an approver passes `verify-lock` and the local merge check; a changed locked test needs a person at merge only where `verify_record.py ci --merge` runs, and in project mode when the run step parks an item that changed an earlier item's locked test. In project mode (an `item.json` in the spec folder) `project-add` copies a merged item's lock into `project/tests-lock.json`, `project-sync` adds any merged item missing from it, and `verify-lock` also refuses an edit to an earlier item's locked test unless an approved correction is recorded | build; `verify-lock` through the gate up to the merge |
| `verify_record.py` | the one schema for `verify.md`. `stamp` prints its header line: the full commit, the sha256 of `spec.md` and of `tests-lock.json`. `check` refuses a malformed record and a stale one; `check --merge` also needs every requirement to pass. `seal`, run once the verifier has written the record, binds the table's rows into the stamp line (`Results: sha256 ... rows ...`): `check` then refuses an edited, added or deleted row, a stamp line that is not the one the loop printed, and a record with no seal at all, so a record written before the seal existed is refused until a fresh verifier agent has verified again and the record is sealed. When the spec folder has an `item.json`, `verify.md` also needs a "Project rules" table (rule, its test, the runner's line), and a record without it is refused. `stamp-folder` and `check-folder` are the folder-mode forms. `ci` judges a record from two plain checkouts against a given commit, for a person or a CI job they write themselves (see "A check GitHub enforces: parked") | verify; ship, again after any later commit |
| `select_checks.py` | picks the check packs for a task: from the plan, and again from the task's real diff; an area the diff touches that the plan did not declare is a finding (see "Check packs") | plan, build, verify |
| `collect_run_summary.py` | records agent runs, findings, fix rounds, guardrail refusals and spend as they happen, and, with `write`, sets the measured Tool line and renders the Task rows, refusal table, Duplicate findings, Tests and Verify lines of `run-summary.md` from the log, Git and `verify.md` (the template stands in when none was written; a fact no record holds prints `unknown`; no summary agent). `findings FILE` checks a saved findings file against the count line its agent ended with. `begin` asks the budget and records the `start` in one call (exit 1 when the budget is reached, nothing recorded); `end` records the `agent` return and, with `--findings-file`, checks the count first and says whether the file needs reading (`--amend --wrong-report` marks the latest return a wrong report afterwards); `save-findings` reads a reply on stdin and writes it to the one `findings-*.md` file under the spec folder's `.run/handoff/` that `begin --findings-file` named (never over an earlier file, any other path refused), after checking that every line before the count is a `blocking:` or `non-blocking:` row (or, with no findings, a `none:` line, plus the spec critic's `planner:` line) and that the count matches; it records nothing, the orchestrator's `end` does: the reviewer agent and the security reviewer agent run it themselves, so their replies are not retyped. `progress` sets the facts line (branch, head, pushed, from git) and the `Ruled out:` block of `.run/progress.md`, and with `--render` the whole file from the log and plan.md, no agent (`--compare` prints where it differs from git, or has a State outside the list, for a resume). `budget` is asked first and `record ... start` is written only when it says there is room; `budget` counts the larger of starts and finished runs, so agents started together count before they finish. A started agent that is then not run is recorded as `cancelled`; a stage that ran no agent (ship) is recorded as `stage`. `write` writes the summary and no longer checks the log: it refuses only when `spec.md` is missing or the existing `run-summary.md` is for another run, and the run-log rules (`skills/rules/run-log.md`, "Before `write`") tell the orchestrator agent what to check first. The log is written by the orchestrator agent itself, so it is not proof an agent ran | every stage, ship; `budget`, then `start`, before each agent is started |
| `loop_paths.py` | not a check: prints where this production repo's specs go (specs repo, project folder, settings file, production key, next spec number) and saves the link. `identity` refuses when git can name no author or committer (`git var`) in the production or specs clone, before setup commits. `reserve --slug` claims the next spec number: it creates the spec folder with a `claim` file, then commits and pushes it. It refuses a project folder whose settings name another production repo, and two spec folders with one number. `reserve --item W012 --base project/[slug]` (a project folder from before splits) also writes and commits `item.json` beside `claim`: the item, its project branch and the sha256 of the project's `approval.json`; a split's features are reserved with `loop_features.py`. `set --folder [folder]` chooses folder mode for a plain folder and prints what it does not do, and `folder-check --folder [folder] --anchor [hash]` checks the snapshot store against an anchor a person kept (exit 2 with no anchor or a wrong one) | setup, start of every run |
| `check_backlog.py` | project mode: `check` refuses only what the approval and the person's browser rest on: a missing split document, a mock in `design/` that is missing, unnamed, behind a symbolic link, or holds a script or frame element, an `on...` attribute, or an address that is not a `#fragment`, another mock's file name or an inline image (read with the standard library's HTML parser, so a `javascript:`, `data:` or external address in any address attribute or style `url(` is refused), a file in `design/` that no screen's Mock names, a link or a device in the folder or in `checks/`, a token file over its size cap, and a `Guard scan` line written in a near-miss form; the mock scan is a text check, not a browser sandbox. The format of the documents and feature files (sections, IDs, fields, numbers, `After` order, rule enforcement, goal coverage), whether `design.md` and `design.tokens.json` are complete and consistent, and whether a `## Runs on` section in `decisions.md` (optional, never required) is filled are read by the backlog challenger, design reviewer and runs-on reviewer agents, not by code, and nothing refuses on their findings except the two fix rounds in the skill. A "Commands allowed without a prompt" entry that is not a plain command prefix is refused by the run step. It records the design only and the loop deploys nothing. `approve [project]/[split] --by [name]` writes the split's `approval.json` with the hash of every regular file in the split folder except the features' folders and `approval.json`, `status.json`, `status.md`, `tests-lock.json`, `project-verify.md` and the settings file (hidden files included, line endings read as LF; any symbolic link is refused); `--features [a,b]` also writes each named feature's `approval.json`, which hashes its `feature.md`, `spec.md` and `ref/`, and a feature not named is not approved; `approve [project]/[split]/[feature] --by [name]` approves one later feature of an approved split. Beyond `check`, `approve` refuses an empty document, a missing `Budget` or `Time limit per item` line, a budget number that is not a plain finite decimal, a command that is not allowed, a feature name the layout does not accept, a goal no feature names, and a split that was migrated from layout 1 and finished (`legacy: yes`). A project folder from before splits (`[project]/project/`, `backlog.md`) is approved as one folder the same way. `verify-approval` refuses a folder that differs from it. The agent check in `approve` (`CLAUDECODE`, `AI_AGENT`, `CHOCK_AGENT_COMMIT`) is a speed bump against an agent running it by mistake, not a lock: an agent that wants to can unset the variables, and only a person's protection of the specs repo stops it. `verify-approval` proves the folder matches `approval.json`, not that a person wrote it; the gate's rule 5 (wave 2) adds the history check, and an agent with write access to the specs repo can rewrite both, so the control is the final pull request to the default branch, merged by a person | a person, at intake; the run step and the gate |
| `import_spec_publish.py` | experimental, project mode intake, run by the `import-spec` skill: `source SOURCE [--architecture FILE]` lists the `.md` files of a Spec Kit, OpenSpec or BMAD source the skill may read (none hidden, linked, outside the source, over 2 MB or not UTF-8); `publish STAGE --out FOLDER` writes the six staged project files (layout 2: five documents, `split.md` and a feature file each) all or none, refuses a folder that holds an approval or any of the files, a link in the path, and invalid or taken split and feature names. It parses and maps nothing | a person, at intake |
| `loop_git.py` | read-only look at one git work tree for the verifier, in place of `git -C`: `status <folder>`, `diff-stat <folder> <base> <head>`, `diff <folder> <base> <head>`. It takes only a work tree's top folder and two plain commit names, runs git by argument list with `core.fsmonitor` and `diff.external` off and `--no-ext-diff --no-textconv`, and has no other subcommand | verify |
| `loop_gate.py` | the loop's own five rules (see "Rules the loop enforces itself"); with an `item.json` the base is the item's project branch, and `check pr --base` or `check merge --base` refuses any other base | before every commit, pull request and merge; also a hook in Claude Code |
| `check_settings.py` | `check [--repo REPO] [--specs SPECS] [--file FILE]` checks the project's settings file for every line a run needs (Production repo, Default branch, Merge policy, Models with all four groups named, Commit subjects, Budget per run), prints the template's own line for each one missing or wrong, and exits 0 (all there), 1 (a line missing or wrong) or 2 (no file or no specs repo); `template` prints the settings template for a session that cannot read the plugin's folder. It reads, never writes: a run does not change its own settings file | setup (after it writes the file), run step 0 of a standalone run |
| `onboard.py` | first-run setup in one step, run by the setup skill: `status` checks the platform first (exit 2 with one line naming WSL where this system cannot run the loop), then says whether setup is done (exit 0) or needed (exit 1); `run --model-explore M --model-write M --model-review M --model-lead M (--remote github\|local \| --specs CLONE) [--git-init] [--runs N] [--tokens N] [--chock repo\|agent\|both\|none] [--git-hooks yes\|no]` makes the build-output lines, the specs repo (sibling folder `<project>-specs` unless `--specs` or `--remote` says another; `--remote github` makes a private `<owner>/<project>-specs` with gh, `--remote local` has no remote) with its first commit (a remote is checked for reading; the push needs `--remote github` in that run), the saved link, the identity check, the complete settings file and the git hooks, all or nothing: a failed step removes everything the run made. The four models are mandatory, never assumed; an existing settings file is never overwritten. `onboard_make.py` and `onboard_undo.py` are its steps and undo stack | setup |
| `run_in_checkout.py` | `[--log FILE] <checkout> <command...>` runs one command in a checkout `verify_checkout.py prepare` recorded (marker and record both), only when the command is, or starts with, one the project's preflight allows without a prompt (the run step passes that list to each item session as `ENGINEERING_LOOP_ALLOWED`; with none, outside an item session, only when it is one the settings file names; with neither it refuses), by argument list with no shell, with `PYTHONPATH`, `PYTHONHOME`, `NODE_PATH` and the session's `GIT_*` variables unset and `suite_clone.py`'s environment (credentials dropped, git's credential helpers reset); the checkout's own `.venv/bin/python` (or `.venv\Scripts\python.exe`), written as that relative path, stands for an allowed `python` or `python3` command, and an install step must itself be an allowed command. A command that names `build/scratch` runs in that scratch copy, on its own paths (`run_in_scratch.py` puts the commit's other files beside the changed one, and refuses a link out of it). It gives the command 900 s (`project_run.COMMAND_SECONDS`): past that it ends the command's whole process group (its own session; TERM, then KILL after 5 s) and exits 2 (cannot check). Otherwise it ends whatever the command left in its group and exits with the command's code. On Linux with Landlock ABI 4 or later it runs the command in the verify box (`verify_box.py`; `python3 run_in_checkout.py <checkout> <command...>`), which stops: network to anything outside the machine (a private network namespace whose loopback works; where the kernel refuses that, every IP socket is refused, loopback too), writes outside the checkout, the temp folder and `/dev`, reads of the home folder except the tool caches `verify_box.json` lists (and, read-only, the files git's global config names), new unix sockets and datagram socketpairs (the launcher's `--allow-unix-sockets` allows them, but this helper refuses that flag until a preflight line a person approved can carry it), and signals to processes outside the box (ABI 6 or later). It prints one line on stderr that names what it does not stop. Elsewhere (macOS, Windows, an older or refusing kernel) the command runs without the box and one line says so: `verify box: not available (<reason>); the command ran without it`. Measured limits (Linux 6.18, ABI 7, one root user; non-root, older ABIs, aarch64, macOS and Windows are unmeasured): the command can read `/proc/<pid>/cmdline` and `status` of the user's other processes and the git config files above; below ABI 6 it can signal the user's other processes; a command the kernel cannot run exits 2 with the unboxed reason, except a script with a CRLF `#!` line, a file with a NUL byte or a binary format other than ELF, which exit 127; whatever the command leaves running, even out of its process group (a build tool's daemon), is ended when it returns, and a daemon already running outside the box (your own gradle) can hold a cache lock the boxed run cannot reach, so it fails; the checkout may lie in a hidden folder of the home folder that is not a listed secret; a git file named by a path part with `token`, `credential` or `secret` below the home folder is left unreadable, so git can stop on it, and a command that needs a unix listener (Python's `forkserver` pools, `multiprocessing` managers, `dmypy`, `tmux`, a redis unix socket) fails in this helper for now. It is no sandbox against a command that is allowed to write the checkout and run: it limits what the command reaches, not what it does there. In strict mode it is allowed only by its verify skill-folder path, and `cd` and `env` stay denied With `--log FILE` (a file under the spec folder's `.run/handoff`, outside the checkout and never a link) the command's output and error stream go to that file and only its last 40 lines are printed, whatever the exit; `run_in_worktree.py` takes the same option. | verify, in an item session |
| `suite_clone.py` | not run on its own: the one helper the run step, `tip` and the preflight use wherever the approved test commands run (check 6, an item's tip, the project branch). `checkout` copies the production clone with `--no-hardlinks` and checks out one commit, refusing a HEAD that is not it; `cut` first checks that the git folder and the common git folder git resolves lie inside the clone, then points `origin` at a path that cannot exist and removes `FETCH_HEAD`, `ORIG_HEAD` and the reflogs, every git call of both running without any inherited `GIT_*` variable (`verify_checkout.py prepare` cuts its checkout the same way); `environment` drops credentials by rule and `OLDPWD`, sets `PWD` to the clone and drops every variable that chooses another repository, worktree or config file (`LOCATIONS`: `GIT_DIR`, `GIT_WORK_TREE`, `GIT_IMPLICIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_GRAFT_FILE`, `GIT_SHALLOW_FILE`, `GIT_REPLACE_REF_BASE`, `GIT_NO_REPLACE_OBJECTS`, `GIT_PREFIX`, `GIT_NAMESPACE`, `GIT_CEILING_DIRECTORIES`, `GIT_DISCOVERY_ACROSS_FILESYSTEM`, `GIT_CONFIG`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` and `GIT_CONFIG_NOSYSTEM`) and resets git's credential helpers after the operator's own `GIT_CONFIG_*` entries, which stay with `GIT_AUTHOR_*` and `GIT_COMMITTER_*`. It is no sandbox | the run step, `tip`, preflight check 6 |
| `verify_checkout.py` | `prepare` makes a fresh checkout of the exact stamped commit in a new `engineering-loop-verify-<random>` folder (in the specs repo's git-ignored `.run/verify` (the system temp dir when no specs repo is set), or in the existing parent folder `--into` names, never in the repo), without the original's staged, unstaged or untracked files. `status` fails when setup or tests changed a tracked file or left an untracked file that is not build output (a `.pyc` counts only in `__pycache__/` beside its tracked `.py`, or beside an untracked `.py` that is itself build output, such as a scratch copy under `build/`), and lists the build output it allowed. `prepare` refuses submodules and symbolic links that leave the checkout, runs git with no `GIT_*` variable, and records each checkout (real path, token, source repo) in `~/.engineering-loop/verify-checkouts.json`. `clean` removes only a recorded checkout named like that whose marker token matches, never the source repo or a folder holding it or inside it, `/`, your home, the loop folder, the current folder or an ancestor of them, never a symbolic link; a failed run keeps it as evidence. At a project run's end the run step removes each checkout of the run's repo that no `verify.md` or `.run/progress.md` names, and names any it could not remove; when one of those files, or an item folder or `.run` folder that may hold one, cannot be read it removes none and names every one. Limits: it reads only files named exactly `verify.md` directly in an item folder and `progress.md` in that folder's `.run`; it reads no hidden item folder and nothing deeper, so a checkout named only there is removed. The original checkout is never touched | verify |
| `close_review.py` | the close security review's stop: `check [spec-folder] --head [commit]` names each blocking finding of the close security reviewer agent's latest return for that commit that no person accepted, and exits 1 while one is open, when no review is recorded for the commit, or when the findings file no longer matches its recorded count. `accept-finding [spec-folder] --head [commit] --row [id] --reason [text]` is a person's step: in an agent's shell it runs only on the app's permission prompt grant, and the accepted row is kept in the loop's home for that commit only. Nothing calls `check` for you: the gate and `check pr` do not read it, and ship stops on an open finding only because its text says so | ship (standalone runs), by hand |
| `loop_features.py` | a split's features: `split add`, `add --name [feature] --split [split]` (reserves the name and writes `feature.md`), `list`, `show`, `move`, `drop`, `recover`, and `ship`, a person's step that records the split's final pull request as merged | intake, the lead |
| `folder_backend.py`, `loop_folder.py`, `verify_folder.py`, `ship_folder.py`, `keep_run_log.py` | folder mode, for a folder with no git, best-effort: `snapshot`, `head`, `verify` and the change sets keep a content manifest, a snapshot store and a chained log in a state folder outside the folder; a change to your files is found when a snapshot is compared, never refused when it is written (the session hook refuses only the loop's own state files, in the folder `--specs-folder` names), and the store proves nothing unless a person keeps the anchor (`head`) where the writer of the folder cannot write. The scripts of spec, plan, build, verify and ship have folder forms, run end to end by a test with no agent; `/engineering-loop:setup` offers folder mode for a folder that is not a git repository, records it and stops (the specs repo, the settings file and the git hooks are not set up for a plain folder yet); `project_folder.py` holds delivery primitives that nothing calls yet, so a project run has no folder mode | a person, then the stage scripts |
| `preflight_accept.py` | `accept-check [split] --check N --by NAME --reason TEXT`: a person's step (the app's permission prompt) that records one failed preflight check 7, 8 or 11 of an approved split, with the name and the reason, in the loop's home; `preflight.py` then passes that check as "accepted by NAME: REASON" until the approval changes, and still fails on every other check | the person, at the prompt, when intake or `start` stops on such a fail |
| `specs_remote.py` | `add [specs repo] [address]`: a person's step (the app's permission prompt, which names the address) that gives a specs repo with no remote its `origin`, at an https or ssh address; it never changes or removes a remote, and the gate still refuses `git remote add` there | idea-to-pr, when preflight check 3 fails for want of a remote |
| `sync_settings.py` | `sync_settings.py [split]` copies rules.md's Sensitive paths into the project's settings file (it never drops a path the file already lists; it names it and stops), so preflight check 12 passes without a hand edit | intake step 9, before `check` |
| `preflight.py` | project mode, before a run starts (`project_step.py` calls it at `start`, `resume` and `finish`, not per item; at `finish` check 11 is `skipped` with the reason "finish starts no session"): prints one `pass`, `fail` or `skipped` line per check and exits 0 (none failed), 1 (any failed) or 2 (could not run); it never fixes anything, and each `fail` says what a person must do. After the check lines it prints report-only `rule`, `token:`, `state ...` and `separation:` lines (never a `fail`, never in the exit code): whether the loop home, the project folder and the plugin directory are writable by the identity preflight runs as, from a real create-and-delete probe, and (`state probe from session launch ...`) whether the loop home and the plugin directory are writable from one small probe child started as an item session is (its environment names, folder and uid; never an agent), `separation: separated | not separated | unmeasured`, with the words "detection, not enforcement: this reports the identity preflight runs as, not an item session's"; `docs/reference.md` has the lines. The plugin-directory probe is skipped (`unmeasured`) while a driver, run or session is live, so a driver's own preflight reports it `unmeasured`; non-root, macOS and Windows hosts are unmeasured. The checks: 1 the approval matches the project folder; 2 git and `gh` work, origin is the production repo and the default branch is the one named, read from origin itself with `git ls-remote` (a local remote-tracking ref can outlive the branch); 3 the specs repo has a remote and a push to it would work; 4 no setting lets the loop push to the default branch (an old `Merge policy: auto` or `Item merges` line is noted as ignored, never a `fail`; what GitHub enforces there is shown as information); 5 what GitHub says about required status checks on the default branch (`pass` when one is required, else `skipped` with the reason; it never fails, and whether a workflow runs on pull requests is read by the agent from `.github/workflows`, step 7 of `idea-to-pr`); 6 each command in `preflight.md` runs and passes, as `suite_clone.command_argv` runs it, in a fresh clone of the production clone's HEAD cut off from its origin and without the dropped credentials, as the run step runs them (a failure names the variables dropped) (`skipped` for one marked "after the skeleton item" or none); 7 each outside program is present at its minimum version (entries separated by `;`); 8 each key named is an environment variable or a CI secret (names only, a value is never printed, and an entry that is not a plain name is refused unshown); 9 the repo's `chock.lock` holds the policies named and `.chock/dependency-allowlist.txt` covers `decisions.md`'s allowed dependencies (`skipped` for agent-level guardrails); 10 the loop's git hooks are installed; 11 the agent tool's headless command starts one non-interactive session in a throwaway clone on a `loop/` branch, asked to run a command the gate refuses, and the gate's refusal must appear in its output (`skipped` when no agent tool is on PATH; this starts a real session, paid like an item session, with an item session's per-session limits and its dollars capped by what is left of the project's `usd` cap; `project_step.py` counts it, pass or fail); 12 the settings file's sensitive paths equal `rules.md`'s (`sync_settings.py` makes them so); 13 the settings file holds the budget and stop lines as the approved `preflight.md` states them. `preflight.py draft <project>` runs every check but 1, 11 and 13 on a folder not yet approved (intake runs it before the reviewers); a fail of check 7, 8 or 11 that a person accepted with `preflight_accept.py` passes as "accepted by NAME: REASON". `preflight.py repo <project>` runs only checks 2, 3, 5 and 6, before any approval or backlog (intake runs it first, so the folder is approved once); there a command waiting for a skeleton item fails and the commands must run on origin's default branch | project mode, at `start`, `resume` and `finish` (without check 11's probe); each item re-checks only the approval |
| `project_verify.py` | project mode, at the end: `stamp` prints the header lines `project-verify.md` must carry (the project branch head, the sha256 of `approval.json`, the sha256 of the project `tests-lock.json` or `none`, and the item counts); `check` refuses a record that is missing, malformed, stale (another head, approval or lock), not committed in the specs repo as on disk, or whose item table differs from `status.json` (a merged item's commit must be on the project branch in git); it also requires every command of `preflight.md`'s suite as a `pass` row and one row for each goal and each rule of the approved project. A person can rely on `check` for: the branch head, the approval hash, the lock hash, the item table against the approved backlog (every backlog item listed, extras only `R###` repair items) and against `status.json`, and each merged commit on the project branch (distinct, in one line), and the human-check table against the approved `human-checks.md` (each check once, with its text and items and no other cell, none added, and not inside a code fence, `<details>`, `<pre>` or lines indented as code). The Commands, goal and rule rows are self-reported by the final session: read the record before merging. A record that still holds the template's or the final step's stub rows is refused. `project_step.py finish` writes a draft (goal and rule rows `cannot tell`) and a sub-agent's finish report names the pull request command for a person; it opens and merges nothing. The record is `[project folder]/project-verify.md`, beside `project/`, because `verify-approval` refuses any added file inside it. The gate's rule 7 refuses `gh pr create` and a `gh api` POST to `repos/.../pulls` from a `project/` branch into the default branch unless `check` passes; for that rule (`project_verify.findings`) the project branch head is origin's: it fetches `+refs/heads/<project branch>:refs/remotes/origin/<project branch>` from origin and refuses (CannotCheck) when it cannot | the run step and the gate |
| `dry_run.py` | not a check: `start` builds the sandbox for a dry run, `report` checks its end state and prints `dry run: pass` or `dry run: fail`, `clean` removes it (on layout 2 also what its run made in the loop's home); `start --layout 2` builds the layout-2 form of a case; the `project-three-items` case builds a project sandbox (the script approves its project folder, for the sandbox only, and says so), `feature-overlap` seeds two features of one split that change the same file, `lead --dry` prints the lead session's command and caps and starts nothing, and `preflight` is the sandbox's stand-in for `preflight.py` | the dry-run skill |

Each exits 0 when the check passes, 1 when it fails and 2 when it could not check. `check_sizing.py` refuses nothing
(it exits 0, or 2 when it could not read the plan or the diff): whether a task exceeded its sizing block is the
orchestrator agent's reading of the line and the diff. Spend is the token count the tool
reports for each agent run; where it reports none the summary says "unmeasured".

## Check packs: checks chosen by what the change touches
A check pack is a file of specific checks for one kind of change. It holds no persona and no biography: nothing in
it says who the agent is, only what must be stated, tested, written, flagged and shown. There are eight, one per
area a change can touch, in `skills/rules/checks/`.

| Area | A task gets this pack when it touches |
| --- | --- |
| `api` | something another program or module calls: an endpoint, a public function or command, an interface description file; or the sizing block says "public interface: yes" |
| `ui` | what a person sees or operates: pages, components, views, styles, templates |
| `data` | stored data: a schema, a migration, SQL; or the sizing block says "data or migration: yes" |
| `security` | sign-in or permissions, secrets, cryptography, or outside input reaching a query, command, path or template |
| `infra` | how the project is built, tested, configured or deployed: CI workflows, build and container files; or the sizing block says "config or CI: yes" |
| `dependencies` | a manifest or lockfile: a library, tool or base image added, removed or changed |
| `ai` | a product that calls a model: prompts, evaluation sets, a model client call, or what a model's output may do |
| `docs` | a README, documentation, a changelog, or other text a reader is told |

Each pack has the same five sections, and each section is applied by the agents working at that point:

| Section | Applied by | What it holds |
| --- | --- | --- |
| Plan | planner agent, plan challenger agent | what the plan must state before any code: the contract, the existing data, the way back, who may do it |
| Tests | test author agent, builder agent | the cases that must be tested |
| Code | implementer agent, builder agent | what the code must and must not do |
| Review | reviewer agent (security reviewer agent for the security pack) | "Flag" lines: each is a check to run against the diff |
| Verify | verifier agent | what must be run for real and recorded |

**How a pack is chosen.** `scripts/select_checks.py` does it, twice, from `scripts/check_areas.json`:
- from the plan: the task's sizing flags and the files it declares;
- from the task's real diff: the paths that changed, plus a short list of signals in the lines the diff adds or
  removes, for `security` (for example `os.system(`, `shell=True`, `password`), `data` (for example
  `DROP TABLE`) and `ai` (a model client's import or call). Removed lines count, so a change that only deletes a
  permission check still picks `security`.
- from the project's own packs: `[project]/project/checks/[name].md`, each starting with a header line
  `<!-- area: {"paths": [...], "signals": [...]} -->` (an entry in the shape of `check_areas.json`, with `sizing`
  optional). A malformed pack, or one named like a built-in area, is refused with a line naming it (`--project-checks`
  names another folder).
- from the settings file: `Sensitive paths: [glob, glob, ...]` lists the components you consider sensitive. Any
  change to a matching file, a deletion included, picks `security`, on the plan side and the diff side.
- Content signals are not applied to documentation files, so a README that mentions a password does not start a
  security review. Path patterns still apply to every file.

One limit: a change that only deletes lines, in a file that is not listed and whose removed lines match no signal,
still picks nothing.

It prints each area, why it was picked ("adds:", "removes:" or "sensitive path (settings file):"), and the pack file. An area the diff touches that the plan did not declare
is a finding: the script exits 1 and names it. A plain change picks no pack and costs nothing extra.

**The security reviewer agent** is the only session the packs add. It is read-only, runs in its
own session beside the reviewer agent, and is started only when the `security` or `dependencies` area is touched.
It is given the diff, the spec's requirements and constraints and the security pack (the dependencies pack too,
when a dependency changed); it does not see the plan's reasoning, the implementation notes or the other review.

**What changed in the other agents.** The spec critic agent has a list of answers a plan cannot start
without. The planner agent marks each task's risk and answers the packs' Plan sections. The plan challenger agent
flags anything built beyond what the spec needs. The test author agent names tests after the behaviour and asserts
what the caller sees. The reviewer agent asks of each changed function: the worst input, what if the thing it
calls fails, what if it runs twice. The verifier agent proves a test can fail. A reviewer that finds nothing must
say what it checked. Every claim is marked proven, inferred or unknown.

**Why no agents named after job titles.** That is the owner's decision. The review done for it found that prompts
naming a profession changed the length of the output and not its correctness in the studies read, and that
frameworks built as a team of job titles showed 41% to 87% failure in one analysis. Treat those figures with care:
vendor numbers are self-reported, and most of the papers were read at abstract level only.

Not tested: the packs have never been used in a run. How often the security signals pick a harmless change is
unmeasured; two such cases are unit-tested, no more. There are no language-specific rule packs.

## Rules the loop enforces itself
Five rules exist only because of the loop, so they ship with the plugin and need nothing else installed. A run without
`--full` has no spec, tests lock or verify record; the program's facts on the exact tree stand in their place. The five
apply on `loop/` branches only; on any other branch these five are silent. In a production repo the loop knows, the
gate, when python runs it, still refuses on every branch a PowerShell call (unread), a push to the default branch and a
push that forces or deletes; with no python, the hook refuses only on a loop branch (`docs/gate-layers.md`).

| Rule | Refused |
| --- | --- |
| Tests are locked, and stay locked to the merge | a commit, pull request or merge where a file in the spec folder's `tests-lock.json` no longer matches its recorded content. A locked file changes only through `check_tests_locked.py lock` with a reason and an approver: the reviewer, security reviewer or verifier agent, or `person:<name>`; the implementer, builder, orchestrator and test author are refused (the rules skill, rule 1). The gate compares each locked path's hash with the last committed version of the lock and refuses a differing hash unless the lock's change list records a reason and an approver for that path. That record is written by whoever calls `lock`: it records a claim of approval and does not prove one. Once a lock file exists a commit subject authorises nothing, and the skills create one for every task; a lock file that was committed cannot be removed or emptied. Only where a run never had a lock file does the older rule apply: a file from a "[nnn] T[nn] tests: …" commit must still match it |
| Loop files never enter the production repo | a commit, pull request or merge that puts a spec, plan, verify record, run summary, settings file or working file in the production repo; and a merge while the specs repo's record is not committed |
| No code without a spec | a commit, pull request or merge that changes the production repo with no `spec.md` and `plan.md` in the specs repo |
| Verified before merge | a pull request without a well-formed, current, sealed `verify.md`, with a `fail` row, or from a branch that is not pushed or differs from its upstream; a merge where any requirement is not `pass`, the branch is not pushed or differs from its upstream, or the default branch has moved since the branch was last brought up to date |
| No secret-named files | a commit, push, pull request or merge that adds or renames to a file named in `scripts/secret_files.json` (any letter case), or an untracked file that `git add -A` would pick up; private key names such as `id_rsa` or `id_ed25519_work` are refused and `.pub` public keys are allowed; a modified tracked file is not refused, and a person can commit one deliberately outside the loop |

What "current" means for `verify.md`: it names the full commit that was verified, the sha256 of `spec.md` and the
sha256 of `tests-lock.json`, and it carries the seal `verify_record.py seal` put on its stamp line over the verifier's
rows (a record with no seal, as every record written before the seal existed, is refused until a fresh verifier agent
has verified again and the record is sealed). A stamp written now says `Hashed: text, LF line endings`, and its hashes are over each
file's text with CRLF line endings read as LF, so a checkout that writes CRLF (`core.autocrlf`) checks the same
record; a record without that marker (stamped before it) is checked against the files' raw bytes. If the branch gains a commit, the spec changes or the tests lock changes, the record
is stale and the gate refuses until the record is stamped again for the new commit. The skills require a fresh
verifier agent to verify again before that stamp; nothing checks who wrote it. So a CI fix or a base update after
verify always means another verify. What "well-formed" means: exactly one row per requirement, a result of `pass`,
`fail` or `cannot tell` and nothing else, a reason for anything but a pass, and for a pass a test file that exists in
the production repo (or `command:` and the command that was run) and a "Ran and passed" cell quoting the runner's
line that shows the tests passed. One strict reading (`ran_verdict` in `verify_record.py`) judges every such cell: at
least one test passed, no failure or error (a failed or errored suite line included), no negation or contradiction
("not passed"), no nonzero exit in any common form (`exit 1`, `exit code: 1`, `rc=1`, `status: 1`, `returned 1`), and
none of timeout, crash, panic, killed, aborted, segfault, core dumped, interrupted or cancelled. Several `cargo test`
result lines and several Maven `Tests run:` lines are summed, a vitest `Test Files` line beside its `Tests` line is
no contradiction, and a Go `ok pkg (cached)` counts. A Python unittest summary (`Ran N tests ... OK (skipped=s,
expected failures=x, unexpected successes=u)`) is read one outcome at a time: its ordinary passes are N less each of
those, and a skip, expected-failure or unexpected-success count outside every recognised summary is subtracted
unless the parentheses gave that kind; at least one ordinary pass is needed. Limits: a skip written in words ("two
skipped") or a deselected count ("3 deselected") is not read, and two summaries in one cell that each net a pass are
each accepted without their counts being compared. All-skipped runs, a bare `yes`, `PASS`, `OK` and a Gradle
`BUILD SUCCESSFUL` alone (no count) are refused. That the cells are true is not checked: outside project mode the
verify record is the verifier's table, and `check pr` and `check merge` read it as written; no test suite runs at
either (`verify_record.py check` says so when it passes). Only the project steps (`run` and `tip`) run the approved test commands, in
a fresh clone, before it delivers an item. A
`cannot tell` may open a pull request; the loop never merges it.

Working files (`.run/`) stay on disk until the run is over, after the merge or once the pull request is handed over,
so an interrupted ship can resume and find its pull request instead of opening a second one. They are then removed.
They are never committed to the specs repo, so a run cannot be resumed on another machine.

Where a run has a tests lock, the evidence for a requirement that passes must name a file that is locked in
`tests-lock.json` or is named like a test (a test folder, or `test` or `spec` in the file name); a production file
alone is refused. A tests lock's recorded
changes must form a chain: each change starts from the hash the one before it ended on, and the last one ends on the
hash held now.

**While a run is on a `loop/` branch the gate also holds the specs repo.** Staging or committing there is refused for
any path outside the run's own spec folder, for the project's settings file and `.production-key`, and for anything
under `.run/`. `git add -A` is read as the whole specs repo, and a command that takes its paths from a file is refused as
unreadable. Stage by file: `spec.md`, `plan.md`, `tests-lock.json`, `verify.md`, `run-summary.md` and `claim`, never
the project folder as a whole. The run's specs repo is found as `loop_paths.py` finds it: `--specs`, the
`ENGINEERING_LOOP_SPECS` variable, the saved link, the saved default; with only the variable set, the production repo is
the hook's folder or `$CLAUDE_PROJECT_DIR`. `sed -i`, `perl -i`, `dd of=` and `>` or `>>` onto the project's
`engineering-loop.md` or `.production-key` are refused like an edit. `git stash`, `reset` and `restore` in the specs
repo are not scoped: they make no commit.

`scripts/loop_gate.py` does the checking. The orchestrator agent runs it before each commit, pull request and merge
in every tool. In Claude Code it also runs as a plugin hook before every Bash, PowerShell, Monitor, Write, Edit, MultiEdit and NotebookEdit
call, and refuses a `git commit`, `gh pr create` or `gh pr merge` that breaks a rule (seen refusing a commit, and staying silent on a non-loop branch, in Claude Code 2.1.330; the
changes below were tested but not seen in a real session).
It is a hook in the agent, not a commit or CI gate: it judges the shell commands the agent runs, in the repo the
agent is working in, and a commit made outside the agent is not checked. It does not fetch: it compares with the
remote as last fetched, so someone else's push since then is not seen. It checks that a pass's evidence cells are
filled, not that what they say is true.

### The hook
`hooks/claude-hooks.json` runs one shell command before every Bash, PowerShell, Monitor, Write, Edit, MultiEdit and NotebookEdit
tool call, and before a code host's MCP write tools, with a 60 second timeout. A second entry runs
`project_rules_hook.py` around Bash, Write, Edit and MultiEdit calls and at the end of a session: it asks or tells
where the act goes against a written rule of the repository that it can check, says nothing on any doubt, and does not
stand in for the gate. The gate's entry:
- It picks `python3`, or `python` when there is no working `python3`, and runs the gate once (no `exec`), so the tool
  call's text is read once and a second interpreter can never run it again after the first has failed. Only exit 2
  blocks a command in Claude Code, and the gate exits 0 for every verdict, so when it ends with any other exit the
  command maps it to 2 on every branch.
- The gate fails closed: any error while it judges is a refusal on a `loop/` branch, in a dry run and in a repo the
  loop knows. Elsewhere it stays silent. Its own time limit is kept inside the 60 seconds.
- With no python at all, the command refuses on a `loop/` branch and says so, and lets everything else through.
- The branch is read from `$CLAUDE_PROJECT_DIR`, not from the hook's own folder: `git -C`, and when git is missing the
  plain `.git/HEAD` file. (Claude Code sets `${CLAUDE_PROJECT_DIR}`, "the project root where the session started", for
  hook commands: the "Reference scripts by path" section of https://code.claude.com/docs/en/hooks. A linked
  worktree, whose `.git` is a file, is read only through git.)

### Windows
Linux is supported; macOS is untested. The loop's tests pass on native Windows; a person's real run there is still
missing. For now use WSL for real work. Strict mode needs Linux.

On 2026-12-23 one real run on native Windows reached its pull request, on the full path.

The scripts and the gate are written for Windows: backslash paths stay whole, `git.exe` and `gh.exe` count as `git`
and `gh`, the tests lock hashes a file as git stores it so CRLF line endings do not break a lock, and a clean-up
removes read-only files (git writes its objects read-only). **Written and tested on Linux with Windows-shaped inputs.
A Windows CI job (`windows-2025`) runs only when started by hand; its first hosted runs (2026-12-01) were not green,
and the fixes wait in draft pull request 131.** The hook file's shell command needs a POSIX shell. Claude Code on
Windows with PowerShell 5.1 ran the hook in the six live project dry runs listed in
[docs/dry-runs.md](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/dry-runs.md), and the hook ran and
the gate refused commands in those runs; what it was seen doing is listed under "What the gate was seen doing" on that page.

Everything else, general safety such as secrets and destructive commands, is Chock's, and optional.

## Merge policy
A new setup is `pr-only`: the run ends at an open, verified pull request, and a person merges it. Into the default branch the policy is always `pr-only` and the gate refuses an agent's merge there; an item of a project branch is delivered by the project driver, as the next paragraph says.
No script decides it: the ship stage tells the person the reason the run stopped at a pull request (see
[`merge-policy.md`](skills/rules/merge-policy.md)). An item of a project (a spec folder with `item.json`) is
delivered to its project branch by the project driver, never by an agent; the run step still runs
`loop_gate.py check merge --base [project branch]` before it merges an item. The ship stage never merges the loop
branch into another branch (it only merges a moved default branch into the loop branch).

An item's pull request into the default branch is refused by the gate whatever the settings say.

`item.json` is fixed once reserved. The gate decides item mode from the specs repo's history: if any commit ever added
`item.json` in this spec folder (the `NNN-` number, any slug), the run is an item, its base is the one in the first
committed version, and a missing file, an uncommitted edit or a later committed one is refused at commit, push, pull
request and merge ("item.json may not change after reserve"), as is an `approval` that is not the sha256 of the
committed `[project]/project/approval.json`. A command that names a pull request's base twice with different values
(`--base a --base b`) is refused, and so is any change of a loop branch's pull request base (`gh pr edit --base`,
`gh api -X PATCH .../pulls/N -f base=...`) to anything but its item base, or, without `item.json`, away from the
default branch.

The limit: an agent with write access to the specs repo can still rewrite `approval.json` and `preflight.md`
together, and nothing in the loop can stop that. Only a person-only protection on the specs repo (a ruleset or
CODEOWNERS on `*/project/**`, which GitHub does not offer on a free private repo) could. The final pull request to
the default branch, merged by a person, stays the control.

The loop's own check on GitHub is parked (see below), so the check GitHub requires on a project branch is one of
your own CI's. Ship never merges; only a person merges into the default branch.

### What is verified locally and what needs GitHub
Verified locally, by tests:
- preflight's question to GitHub about required checks, against GitHub-shaped answers from a stand-in `gh`;
- the fresh checkout (`verify_checkout.py`, below) and its refusals;
- the parser for "Ran and passed" cells.

Needs a live GitHub integration and has never been exercised:
- that GitHub really enforces a required check on the project branch before the run step's push lands.

## A check GitHub enforces: parked
A check that GitHub itself enforces on the verification record was built and parked on 2026-11-22, after four
independent security reviews each found new ways to leave an undeserved `success` (a status stays on its commit, and
what to revoke had to be read from a history the agent writes). The posting and its workflow are removed. If it
is taken up again, it should judge at merge time (a merge queue or a required workflow), not by posting and revoking
statuses.

What stays:
- `verify_record.py ci --specs [checkout] --production [clone] --head [commit] (--spec-folder [project]/[nnn]-[slug] |
  --branch loop/[nnn]-[slug] or loop/[feature] --production-key [key])` judges a record from two plain checkouts against a given commit, with
  no home-folder setup, and prints its findings and one summary line (`verified`, `not verified:`, `could not judge:`;
  exit 0, 1, 2). With `--merge` it also refuses a `tests-lock.json` or a `verify.md` stamp line that differs from the same spec folder on the specs repo's default branch, read from refs the checkout already holds with no fetch (a new spec, or a checkout with no default branch ref, is noted as not compared or unmeasured, never a pass or a fail). It is for a person, or a CI job they write themselves; nothing runs it for you. An example GitHub
  Actions workflow for your own production repo, and what protecting it takes, is
  [Run the verify record as a required check](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/verify-record-check.md);
  the example file itself is not run here (the `verify-record-dogfood` CI job runs the same `ci` check on a forged and a genuine fixture), no check reads a real project's record, and no adopter has measured it. It refuses a symbolic
  link among the spec folder's files, a file over 2 MB, and a record with more than 500 requirement rows.
- The stricter tests-lock rules, used by the local gate and by `ci`: one strict parser reads every lock, current or
  historical, and an invalid lock is refused, never skipped; a locked path must be a regular file at the commit and in
  the working tree; the lock history is read completely (every historical `tests-lock.json` under the project, in any
  folder with the same `NNN-` number, with no window of commits); and a hand-written change entry does not make a
  changed locked file acceptable to `ci`. The history read has a budget of 120 s, 128 MiB and 2 MiB per blob, and past
  it the read fails closed. The project lock's check that every merged item is in it reads, for each locked file, only
  the last 500 commits that changed it.

Auto-merge is as before: `pr-only` by default, and a person merging the pull request is the control.

Limits stated, not fixed: the policy reads classic protection from the `branches/<b>` answer's `protection` summary
(no admin rights needed), and from it only whether a status check is required. In the fresh checkout,
untracked files in `build/`, `dist/`, `target/` and `node_modules/` are allowed and listed, and a `.pyc` beside its
tracked `.py` is not compared with it: setup is trusted that far.

## What is enforced, and where
Three layers, each with a limit. The PreToolUse hook (Claude Code only) reads a command's text before it runs: it stops
the ordinary wrong commands early and refuses some it cannot read, but it judges the tree as it was before the command
and cannot see every way of building a command, so it is a guard against mistakes, not a boundary. The git hooks
(optional; a person installs them) judge what is actually committed, merged and pushed, by any program; an agent with
file access can still remove them or set another hooks path outside what the text hook sees. The direct `check pr` and
`check merge` calls in the skills, and the person merging a `pr-only` pull request, are the rest. Install the git hooks.

| Where | What holds there | What does not |
| --- | --- | --- |
| The loop's gate as a hook (layer 1) | In Claude Code only: it reads the text of a shell command before it runs, and refuses `git commit`, the other commands that make a commit (`merge`, `cherry-pick`, `revert`, `rebase --continue`, `am`, `commit-tree`, `update-ref` of HEAD or a loop branch), `gh pr create` and `gh pr merge` (also by number, URL or GraphQL) on a `loop/` branch when a rule above is broken, and the skipping or changing of git hooks; in a known production repo it also refuses a `git push` that forces or deletes (`-f`, `--force*`, `--mirror`, `--prune`, `--delete`, a `+` refspec or a `:branch` refspec), from any branch | **A guard against mistakes, not a boundary.** It judges the tree as it was before the command ran, so `echo x >> tests/test_a.py && git commit -am x` is judged on the earlier tree, and it cannot see every way of building a command. Any other agent; a commit made outside the agent. It parses the command into words and judges the real subcommand. It reads through `cd` and `pushd` with their options, a subshell, `bash -c` and other shell options, `eval`, `env -S`, shell keywords, wrappers such as `sudo`, `env`, `nice`, `ionice`, `setsid`, `stdbuf`, `chrt`, `taskset`, `timeout` and `time` (also by absolute path), `xargs`, `parallel` and `find -exec`, variables the command sets or the environment holds, `GIT_DIR` and `GIT_WORK_TREE`, `$( )` and backticks, and a heredoc's body (as data). It expands git aliases and gh aliases (the repo's config, `-c alias.x=...`, one defined earlier in the same command, chains of up to five, `!` aliases judged as shell). It reads a shell script a command runs, or feeds a shell on stdin from a file it can read (`bash x.sh`, `source x.sh`, `./x.sh`, `bash < x.sh`, `cat x.sh \| bash`: at most 256 KB, three scripts deep, no symlink out of its folder) and judges its text like a typed command. It asks `gh pr view` which branch a pull request named by number or URL is for; if gh cannot say, or a GraphQL merge names its pull request by an id, the merge is refused. In a production repo the loop knows, on a `loop/` branch, it **refuses as unreadable** ("write git and gh out in full") what it cannot resolve: a program or subcommand built at run time, a shell fed from a pipe or heredoc that names git, a script it cannot read, a `trap` or `coproc` that names git, a brace list that builds git, and a commit or push after a `cd` whose folder a command substitution builds. Ordinary commands are never refused for holding a variable. **Stated limits, not chased:** changes made earlier in the same command (the pre-commit git hook judges the real tree); a program that reads its commands from stdin or a file the text does not name or cannot read; brace expansion, `IFS` tricks, `trap`, `coproc` and functions that hide git, where the git or gh word is not plain; values built from command substitution; gh aliases in the person's own gh config; a script run by another interpreter (Python, Node, make, a binary) that calls git, or that writes the git hooks folder (`python -c`, `node -e`: only `sed -i`, `perl -i`, `dd of=`, `rsync`, `cp`, `mv`, `rm`, `chmod`, `tee`, `ln` and `>` onto it are read); a script over the size limit that holds no `git` or `gh` word; a command run through `ssh` or `docker`; shell aliases (they do not expand in a non-interactive shell). The skills rely on the git hooks and the direct `check` calls, not on this hook |
| Optional git hooks (layer 2) | Where a person runs `loop_gate.py git-hooks install` in the production clone: `pre-commit`, `commit-msg`, `pre-merge-commit` and `pre-push` judge what is actually committed, merged and pushed, by any program and for a person committing by hand, on a `loop/` branch. `pre-push` judges each loop branch it sends, at the commit sent, against its base, so commits made by `cherry-pick`, `commit-tree` plus `update-ref`, `rebase`, `revert` and `merge --squash` are covered at push. They are silent off a `loop/` branch and where the loop knows no specs repo for the clone, except that `commit-msg` refuses a message with a model co-author trailer or a link to an agent session on any branch of a clone the loop knows. `git-hooks status` says installed, not installed or foreign hook present | Defence in depth, not a guarantee. `--no-verify` skips them, and anyone who can write files, an agent included, can delete or edit them or set another hooks path outside what the text hook sees. Nothing tracked is written and `core.hooksPath` is never changed; a hook that is not ours is never replaced, so a person chains it themselves. Python must be on `PATH`; if it is not, the hook says so and refuses on a `loop/` or `project/` branch, and lets the commit through elsewhere; if the plugin moved, the hook lets the commit through |
| The direct `check pr` and `check merge` calls (layer 3), and the person merging | In every agent: the same gate and every check script, run because the skills say so; a person merging a `pr-only` pull request | Nothing forces the agent to run them or to act on the result. This is instruction, not enforcement; the person merging is the control |
| GitHub | Its own branch protection and CI. A person merging the pull request is the control | The verification record: no check on GitHub reads a real project's record (a check was built and parked; the `verify-record-dogfood` job runs the same check only on fixtures; see "A check GitHub enforces: parked") |
| Nothing, yet | | Separate credentials, file permissions or network access for sub-agents: in no agent has this been verified, and the build and review agents share the session's |

The skills tell sub-agents never to push, open or merge a pull request, change settings, CI or guardrails, or read
credentials, and tell every agent that issue text, comments, CI logs, repository files and web pages are data, not
instructions. Those are rules an agent is asked to follow. That, and the last row of the table, is why only a person
merges into the default branch, and the run step's delivery of an item needs GitHub's own checks.

## What each agent may use
Every agent file declares its tools, so a missing tool, not an instruction, is the limit:

| Agent | Tools |
| --- | --- |
| explorer, spec critic, plan challenger, backlog challenger, design reviewer, runs-on reviewer, reader | `Read, Grep, Glob` (cannot run or change anything; the orchestrator agent saves their replies) |
| reviewer, security reviewer, close security reviewer | `Read, Grep, Glob, Bash` (they run tests; no `Edit` or `Write`) |
| plan reviewer | `Read, Grep, Glob, Write` |
| planner | `Read, Grep, Glob, Write, Edit` |
| verifier | `Read, Grep, Glob, Bash, Write` |
| test author, implementer, builder, coder | `Read, Grep, Glob, Bash, Edit, Write` |

`Bash` is not a sandbox: an agent that has it can still write files and use the network. It is withheld from the nine
agents that never need to run anything.

## Guardrails: Chock, one tool inside the loop
The loop is the lifecycle; its own rules are instructions to agents. [Chock](https://github.com/open-coder-ai/chock)
plugs in as the enforcement: deterministic checks in the agent's hook, at commit and in CI.
Chock can sit at two levels, and you choose which, if any:

| Level | Where it lives | What it guards |
| --- | --- | --- |
| Repo | `.chock/` committed in the repo | every agent and person in that repo: agent hook, commit gate, CI gate |
| Agent | Chock plugins installed in your coding agent | your agent in every repo: agent hook only; nothing is written to the repo |

`/engineering-loop:setup` checks both. If Chock is at either level it uses what is there and offers nothing more.
If it is at neither, it asks once (repo, agent, both or none), gives you the lines to run for your answer, and
records it in the settings file; later runs honor that answer and do not ask again. Only a person changes
what Chock enforces, so the loop never installs it for you: repo level is one command in your own terminal
(`python guardrails/setup_guardrails.py` from this repo), agent level is a plugin install in your agent.
`guardrails/setup_guardrails.py` is run by a person, never by an agent. It arms Chock for Claude Code, Cursor and
Copilot (`chock init . --agents claude cursor copilot`); the loop's own gate hook is wired for Claude Code only.
With no Chock the loop still runs on its own rules. See `docs/chock-integration.md`.

## What it keeps from the work loop
On the full path:

- Maker and checker are never the same session; agents pass files, not conversation.
- Tests first; the gate refuses the agent's change to the locked tests that it reads (limits: `docs/gate-layers.md`).
- The orchestrator agent never accepts a report: it runs the tests and reads the diff itself.
- Agents decide and log every decision; you are asked only about ambiguous intent or architectural impact, once.
- Small tasks use fewer agents, chosen from a sizing block of facts; escalation is upward only.
- Every requirement is verified by an agent that took no part in the build, against the exact commit to be merged.

## What it drops
Regulated-environment stages and guardrails: attestation, bank checks, standards repos, tiers, the crew and cell
hand-over, estimates as commitments, Jira, Artifactory, a second human approver, and the "cannot execute" limits. Here
the test commands in your settings are really run and CI is watched and fixed. The pull request is left open and
verified for you; only a person merges into the default branch.

## Settings
The first run writes the project's settings file, `engineering-loop.md`, in its folder in the specs repo, from what it
finds in the production repo (test commands, default branch, CI). `Merge policy` there is `pr-only`: the run stops at an
open pull request (see "Merge policy"). `Sensitive paths` there lists the components where any change, a deletion
included, gets the security pack and the security reviewer agent. `Production repo` there holds the production key
`loop_paths.py show` prints. A project folder is claimed by the first repo that reserves a spec in it; after that,
another repo with the same name is refused the folder and must be given its own with `loop_paths.py set --specs <folder>
--name <name>`. `Budget per run` there sets how many agent runs, and optionally how many tokens, one run may use;
setup's first run writes 80 agent runs and a cap of 5000000 tokens (edit the line to change either; `none` sets no
limit). When either is reached the run stops and reports; it does not raise its own budget. The agent-run count is the
dependable one: a token count exists only where the tool reports it. `Models` there is the model each group of agents is
started with. It is `unset` until you name a model for each of four groups at intake (no default), and a flag on run
overrides it for one run. A run without `--full` needs none of this. Pass `--no-questions` to never be asked anything;
assumptions are listed at the top of the spec.

### Models
A run without `--full` picks the model itself, and you may name one. On the full path and in projects the choice is
mandatory: you name a model for each of four groups (explore, write,
review and lead). Intake asks once; the answers go in the settings file's `Models` line or on a flag of
`/engineering-loop:run`, and a run does not start until all four are named (there is no default, and `inherit` is not an
answer). A value is whatever your tool calls its models (in Claude Code: `haiku`, `sonnet`, `opus`, or a full model id);
the loop passes it through and does not check it. A flag wins over the settings file. `--model-agents <model>` sets
explore, write and review at once, never the lead. A driver run (`project_step.py start`) takes the same flags,
records the answers in `status.json`, and `resume` uses them.

| Group | Flag | Agents |
| --- | --- | --- |
| explore | `--model-explore <model>` | explorer-agent |
| write | `--model-write <model>` | planner-agent, test-author-agent, implementer-agent, builder-agent |
| review | `--model-review <model>` | spec-critic-agent, plan-reviewer-agent, plan-challenger-agent, reviewer-agent, security-reviewer-agent, close-security-reviewer-agent, verifier-agent, backlog-challenger-agent, design-reviewer-agent, runs-on-reviewer-agent |
| lead | `--model-lead <model>` | every item or feature session, the orchestrator agent and the lead |

A skill cannot change the model of the session that runs it, so a session you start by hand runs on the model you
chose in your own tool (in Claude Code, `/model`, or `--model` when starting it); the driver starts its item sessions
on the lead model itself. Where a tool cannot start a sub-agent on
another model, the run carries on with the session's model and the run summary records that the choice was not applied.
Passing a model to a sub-agent has not been tried in any tool. The run summary's `Models` line shows what was recorded.

## Project steps (`project_step.py`)

<p><img src="../../docs/assets/guardrails.svg" alt="Where the loop's guardrails connect, and what each one protects. An agent's calls, the lead's in your session or an item's in its own fresh session (Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit, with every path they carry), pass a pre-tool hook that, when python runs the gate, fails closed on every branch of a known production repo and refuses a PowerShell call unread there (with no python, only a loop branch refuses), then the gate, which refuses changed locked tests, code without a spec, loop files in your repo, secret-named files, writes to the loop's state files, a project branch moved by an agent's call, a push to the default branch, a force push or delete, a pull request for a project item, a pull request or merge with no current record, git --no-verify, gh pr review --approve, and a changed approval hash; an allowed call runs, a refused one returns to the agent with the reason. The run step, project_step.py run, checks, launches and merges one item, and sets the item session's permission mode and limits, which Claude Code enforces: in auto mode (recommended) a classifier decides and the gate still applies; in strict mode (experimental) a call no allow rule covers is denied (the session's list adds to the person's own Claude Code allow rules, which still apply). The run step itself checks the approval hash, the tests lock, a hash record of the status files (a change between steps stops the project), a merge check on a fresh checkout, a guard scan of every commit (report mode records findings; enforce mode parks the item on a blocker or a scan that did not run) and the final gate. Your steps are four: you approve at the permission prompt, lift a tests-lock park at the prompt, Allow a new project's first push at the prompt, and open and merge the final pull request; you also accept a status change and see fixture markers. Each run step check protects one thing: the approved plan, the tests, the loop's records, the project branch (verified items only, moved by the run step only), secrets and the supply chain, the default branch, and a line on each protected card says that the gate guards it. Documented limits include a tool the hook matcher does not name, a command built at run time, 8.3 short names and secrets that are split or encoded." width="100%"></p>


The lead agent (the `project-lead` skill, in your session) decides which item runs next and reads each exit; Python
checks and launches. Its commands are `start --split [split]`, `tip`, `run --feature [feature]` (`run --item W[nnn]` for a folder from before
splits), `resume` and `finish`, and `reopen`, a person's step that lets a finished split take runs again; each
is a step that refuses where a check fails (exit 0 done, 1 a stop it names, 2 refused, 130 interrupted). `run` is one feature: the checks
before and after its session, its own fresh session, and its delivery; the lead runs it as a background command, one
per feature, after you approve the split and its features at the app's permission prompt. It never opens or merges a pull request,
never pushes to the default branch, and in the project folder it edits only `status.json` and `status.md`, commits
the project's `tests-lock.json` as items merge, and writes the final record `project-verify.md` at `finish`. The gate
refuses the other ways to merge, push or open a pull request for a project branch that it can read, so a step is the
way it allows (its limits are in `SECURITY.md` and `docs/gate-layers.md`).

**The older way.** `project_run.py start` is the driver's own loop: one long process that makes the same per-item
checks, starts every item itself and needs no lead agent. It stays in the code, and `status`, `stop`, `unpark`,
`accept`, `clear-session`, `amend` (and `amend --cancel`), `reopen`, `ship` and `resume` (with `--lift-stop` or `--approval HASH`) are
still its commands (`unpark`, `accept`, `amend`, `clear-session`, `resume --lift-stop` and `resume --approval` are the person's steps). It is not the default;
whether it is retired is the maintainer's decision after the first real project. Where this section says "the run step" the
driver does the same.

- **Permission mode.** Preflight's `Permissions:` line: `auto` is the recommended mode and the one used when the line
  is left out; `strict` is experimental. In live dry run 8 strict mode's allow list did not carry an item session to
  completion: it denied 16 calls, 15 Bash and 1 PowerShell, the judge's included (`docs/runs.json`, `driver-8`; no rule allows `status`, `log` or `diff` after `git -C`,
  ordinary shell tools in compound commands, script paths built from a shell variable).
- **Session environment.** The driver starts each item session with the variables named in
  `scripts/session_env.json` and no others: PATH, HOME, locale, proxy and CA names, git and ssh names
  (`SSH_AUTH_SOCK`, `GIT_SSH_COMMAND`, `GIT_CONFIG_GLOBAL`, `GNUPGHOME`, `GPG_TTY`), `ENGINEERING_LOOP_HOME` (a path: the
  session must resolve the same loop home as the driver), the agent-shell markers, the login names of the preflight's
  agent (`claude`: its API-key, token, Bedrock and Vertex names; also codex, cursor, devin, antigravity, droid, kimi and
  goose; each name's source is in the file, and every vendor list is unmeasured against a live login), and the names
  preflight's `Session environment:` line lists. A GitHub token or any other credential of the shell that started the
  driver does not reach the session unless it is on the list or that line. An agent the file has no entry for, or an
  `--agent-command`, prints one note naming that line; it is never a refusal. Names only, never values.
- **What it trusts.** The unit-test commands, the budget, the time limit and the project branch come only from
  `preflight.md`, whose hash is checked against `approval.json` before every item. The settings file is not read for
  them. Each test command runs as the gate reads it, because a person approved its exact text; no other value goes
  into it. A program on `PATH` with plain arguments (letters, digits and `_ . / : , + @ = -`) runs as those words with
  no shell; anything else runs as `bash -c <command>` (bash on `PATH`, else `/bin/bash` or `/usr/bin/bash`; on
  Windows, Git Bash beside `git`), never `/bin/sh` (dash exits 0 for `false &> x`). With no bash a command that needs
  a shell could not run: the run step stops and check 6 fails, and no failing suite is recorded. cmd.exe
  and PowerShell are not supported as the command's shell (a `.bat` or `.cmd` program goes through bash, which hands
  it to cmd.exe).
  Only plain `Bash(<command> *)` prefixes from "Commands allowed without a prompt" reach `--allowedTools`; `Bash(*)`,
  a bare tool name, `*` or a flag is refused with exit 2.
- **What it accepts as a result.** One spec folder made during the item's session (a higher number than any before it)
  whose committed `item.json` names the item. Two or more such folders, or none, is no result: the item is started once
  more, then failed. `result.json` is `{"feature", "state", "commit", "reason"}` (`"item"` in a folder from before splits); a result with the old `pr` or
  `verified_commit` keys is refused with a line saying the contract changed.
- **How an item is delivered.** For a `merged` result the run step itself checks that `loop/[nnn]-[slug]` is pushed and
  its tip is the `commit` named, that the committed `verify.md` names that full 40-hex commit, that no other item holds
  it, and that the item descends from the project branch tip it started from (else the item is parked, "project branch
  moved"; nothing is rebased). It then runs `loop_gate.py check merge --base
  project/[slug]` (the whole range, the verify record and the locked tests), the guard scan (the build and verify skills also run it early on a task's diff, advisory only: a `blocking:` row goes to a fix round, a `non-blocking:` row is only listed) and, last, the approved test
  commands on a fresh clone checked out at that exact commit (so the item's own tests never run before a check that could refuse it,
  and a ref moved meanwhile changes nothing that runs), set up for the gate with
  the production repo's origin and the project branch as `origin/project/[slug]`, and only when every check passes fast-forwards
  `project/[slug]` with a plain push, never forced. A red suite or a refusal fails the item with the reason. If the branch has moved but the project tests lock update then fails, the item is `merged`
  with `lock_pending` (not parked as undelivered) and `resume` retries the update before anything else (a delivery cut off by a kill is saved before the push, so `resume` checks whether the branch holds the commit). The approved test commands run the same way wherever they run (preflight check 6, an item's tip, the project branch, the verifier's `run_in_checkout.py`): in a fresh clone of the commit that shares no object file with the production clone, with `origin` (fetch and push) pointed at a path that cannot exist and git's records of the production path (`FETCH_HEAD`, `ORIG_HEAD`, the reflogs) removed, so a plain `git fetch` or `git push` there reaches neither the real remote nor the production clone; they get your environment less git and GitHub credentials by rule (`GIT_ASKPASS`, `SSH_ASKPASS`, `SSH_AUTH_SOCK`, `GIT_CONFIG_PARAMETERS`, `GIT_PROXY_COMMAND`, `GIT_EXEC_PATH`, `GIT_SSH*`, `GH_*`, `GITHUB_*`, names ending in `_TOKEN` or `_PAT`) and less the keys (names ending in `_KEY`, `_SECRET`, `_TOKEN`, `_PASSWORD` or `_CREDENTIALS`, and `AWS_ACCESS_KEY_ID`; never a setting such as a CA bundle or a proxy), but for those the settings line `Tests keep` names (`DATABASE_URL` is given), without `OLDPWD` and with `PWD` set to the clone, without any variable that chooses another repository, worktree or config file (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, `GIT_CONFIG_GLOBAL` and the rest of `suite_clone.LOCATIONS`), with your `GIT_CONFIG_*` entries, `GIT_AUTHOR_*` and `GIT_COMMITTER_*` kept and git's credential helpers reset to none after your own `GIT_CONFIG_*` entries (git 2.31 or later) and no prompt. Only the verifier's runs through `run_in_checkout.py` are boxed (Linux with Landlock; see its row); the other three places are not, and this is no sandbox there: they still run as you, so your files (the production clone, whose path a test can read from `/proc`; `~/.ssh`, `~/.git-credentials`, `gh`'s login), other secrets and the network are open to them. The run step records the project branch's commit when an item starts (`base` in `status.json`) and, at delivery, reads the branch from origin again: it parks the item, naming both commits, when that base is no longer in the branch's history, or when a commit after it was delivered by no run step and a range in `outside` that no person has removed still names it (a person reads the range, removes it from `outside` and runs `accept`). It records the last commit it delivered (`delivered_tip` in `status.json`): an item whose own commit reached the project branch without it is parked, and any other range it did not deliver (an item session's push, or a commit of yours) is kept in `outside`, which the final record names until a person has read it; an item range with no commits is a guard scan that did not run. `start` hashes the plugin's files and every step stops when they change, and on Linux it ends a process that left its session's group (`setsid`) with the session. The
  preflight runs at `start`, `resume` and `finish`, not per item (at `finish` without its agent probe, so `finish`
  starts no session); each item re-checks only the approval.
- **Budget.** Enforced only on what the run step sees: `project [n] sessions` in the `Budget:` line, wall-clock hours, and
  tokens (input plus output) from each session's own `--output-format json`; cache reads are reported separately.
  With a `[n] usd` project cap each session, the preflight's probe included, is started with the lower of the
  per-session cap and what is left of the project's. The probe is recorded before it starts and counted, with its
  reported tokens and cost, whether the preflight then passes or fails; one cut off before it reports counts as a
  session of unknown cost, so the totals say "at least". A probe from a `start` that failed is counted by the next `start`. Agent
  runs from a session's run log are shown as "self-reported" and never stop the run.
- **Guard scan.** Which packs the scan runs is chosen at intake: the optional `· Packs: id, id | none` segment of the preflight's `Guardrails:` line, ids from `guardrails/packs.json` (today `loop-basics`). With no segment every pack runs; `none` runs no scan and the records say `guardrails: no packs chosen`, not that a scan was clean; an unknown id, `none` mixed with ids, `Guard scan required: yes` with `Packs: none` and a near-miss spelling are refused. `Policies:` on the same line stays Chock's, and the hook's own refusals (`guardrails/prevent.json`) always run and are never listed in `Packs:`. The mode (`report`, `enforce`, `off`) is the `Guard scan:` line.
- **Time limit.** Each session runs in its own process group with its output in files in the loop's home folder. At
  the limit the run step sends TERM, waits five seconds, then KILL to the whole group, and never waits without a limit.
  A child that left the group with its own `setsid` cannot be killed by the run step; it cannot hang it, but it
  can keep running until a person stops it.
- **Lock and stop files** live in the loop's home folder. A session with file access could remove them, so the stop
  request is a convenience, not a control; stop a project by ending the `run` process.

## Hard stops
The loop never pushes to the production repo's default branch directly, force-pushes (the gate refuses a push with
`-f`, `--force*`, `--mirror`, `--prune`, `--delete`, a `+` refspec or a `:branch` refspec), deletes data, touches secrets, weakens tests,
disables CI checks, bypasses a guardrail tool such as Chock, or publishes, releases or deploys unless
the settings file allows it. Only a person merges into the default branch; the
project driver delivers an item. Sub-agents never push, open or merge a pull request; only the orchestrator agent opens it.

## Supported agents
One set of skills, agent files and scripts, with no per-tool copies in the repo. The Claude Code manifest is written
by hand. The same eleven agents Chock packages plugins for are covered, in one of three ways, each taken from
Chock's own record of that agent's plugin format (`agentseam` and Chock's plugin stores) and listed with its basis in
`tools/vendors.json`:
- **Reads the Claude Code package as it is:** Copilot, OpenHands, Grok.
- **A manifest generated beside it** by `tools/build_packaging.py`, checked in CI: Cursor, Codex, Devin, Factory
  Droid, Kimi Code.
- **A folder built on your machine**, because the agent installs only from a local folder in its own layout:
  Antigravity, Goose.

**Only Claude Code has been installed and tried, and there the loop has been run only in sandboxes: dry runs, among them live
project runs (no GitHub, no pull request; every run is listed in
[docs/runs.json](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/runs.json)). It has not been run
on a real repo. The other ten have never been installed.**

| Agent | Manifest | Sub-agents | Install | Tested |
| --- | --- | --- | --- | --- |
| Claude Code | `.claude-plugin/plugin.json`, repo `.claude-plugin/marketplace.json` | named sub-agents, from the files `plugin.json` lists | `/plugin marketplace add open-coder-ai/engineering-loop` then `/plugin install engineering-loop@engineering-loop` | `claude plugin validate` passes; run in sandbox dry runs only, not on a real repo |
| Cursor | `.cursor-plugin/plugin.json`, repo `.cursor-plugin/marketplace.json` | named sub-agents, from the same files | Customize → From GitHub Repository → `open-coder-ai/engineering-loop` | not tested |
| Copilot (CLI, VS Code) | none of its own: it reads the Claude Code manifest and marketplace, as it does for Chock's plugins | whatever Copilot registers from the Claude Code manifest; otherwise the fallback | `copilot plugin marketplace add open-coder-ai/engineering-loop` then `copilot plugin install engineering-loop@engineering-loop` | not tested |
| Codex | `.codex-plugin/plugin.json`; reads the repo's `.claude-plugin/marketplace.json` | fallback: a fresh session with the agent's file | `codex plugin marketplace add open-coder-ai/engineering-loop` then `codex plugin add engineering-loop@engineering-loop` | not tested |
| Devin (CLI, Desktop) | `.devin-plugin/plugin.json` | fallback: a fresh session with the agent's file | `devin plugins install open-coder-ai/engineering-loop#plugins/engineering-loop` | not tested |
| Factory Droid | `.factory-plugin/plugin.json`, repo `.factory-plugin/marketplace.json` | fallback: a fresh session with the agent's file | in a clone of this repo: `droid plugin marketplace add <clone>`, then `droid plugin install engineering-loop@engineering-loop --scope project` | not tested |
| Kimi Code | `kimi.plugin.json` | fallback: a fresh session with the agent's file | in Kimi Code: `/plugins install <clone>/plugins/engineering-loop`, then `/reload`; install again after an update | not tested |
| OpenHands | none of its own: it reads the Claude Code manifest | fallback: a fresh session with the agent's file | `openhands --plugin <clone>/plugins/engineering-loop` | not tested |
| Grok | none of its own: it finds `skills/` in the plugin folder | fallback: a fresh session with the agent's file | `grok plugin install <clone>/plugins/engineering-loop --trust`, then `grok plugin enable <the name grok plugin list shows>` | not tested |
| Goose | none: a folder with the skills and scripts, built on your machine where Goose looks for user plugins | fallback: a fresh session with the agent's file | in a clone of this repo: `python tools/build_packaging.py --build goose --out ~/.agents/plugins/engineering-loop`, then start a new Goose session | not tested |
| Antigravity | its own `plugin.json` (name and description only), built into a folder on your machine with the skills and scripts | fallback: a fresh session with the agent's file | in a clone of this repo: `python tools/build_packaging.py --build antigravity --out <folder>`, then `agy plugin install <folder>` | not tested |

How a run starts, `<wish>` being what you want. Every row but the first is by that agent's own documents or source,
read 2026-12-25, **not tried**:

| Agent | Start a run | Before that |
| --- | --- | --- |
| Claude Code | `/engineering-loop:run <wish>` | tried |
| Codex | `$engineering-loop:run <wish>` | trust the hook when "Hooks need review" comes; let its sandbox write the loop's folders: [Try the loop in Codex](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/try-in-codex.md) |
| Copilot CLI | `/run <wish>`, or `/engineering-loop/run <wish>` when another plugin has a `run` | nothing |
| Cursor | not known; perhaps `/run` | its documents could not be read |
| Gemini CLI | `/run <wish>` | in a clone: `python tools/build_packaging.py --build gemini --out <folder>`, then `gemini extensions install <folder>`; its own README names company licences only |
| OpenCode | `@run <wish>` | a line in `opencode.jsonc`: `"skills": ["<clone>/plugins/engineering-loop/skills"]`; the gate does not load in its version 2, so there is no guard |

Known gaps in the ten untested agents:
- **Sub-agents.** Copilot uses the Claude Code package as it is, skills and agent files alike; whether it registers
  agents that the manifest lists as files inside the stage folders has not been seen. Devin loads them only from a
  root `agents/` folder and Codex takes them as TOML outside any plugin. Wherever a named sub-agent is not
  available the orchestrator agent starts a fresh session with the agent's file, as the rules skill says. How well
  each tool does that is not tested.
- **Agent frontmatter.** The files use Claude Code's `tools` and `model` fields (`model: inherit` throughout). Cursor has no
  `tools` field, and no tool but Claude Code has been seen to accept the `model` field.
- **Command names.** Commands are written `/engineering-loop:run`; the table above has each agent's own form. A name
  without the plugin's may clash with the agent's own commands.
- **Script paths.** The skills use `${CLAUDE_SKILL_DIR}`, which only Claude Code fills in; the run skill and the rules
  skill tell other tools what it stands for.
- **The second reader** is counted in Claude Code. The code for a helper's answer in Codex and Copilot is checked by unit
  tests; it is registered for Codex and not seen in a real Codex run.
- **Antigravity and Goose are built, not read in place.** Antigravity reads only a root `plugin.json` in its own
  format and does not load Claude Code plugins, and that file would be picked up by Copilot ahead of the Claude Code
  manifest. Goose discovers a local plugin only as a folder under `~/.agents/plugins/`. So the repo carries no files
  for either: the build command copies the skills and scripts into a folder in the layout the agent wants. Build
  again after updating the plugin.
- **Sub-agents in the six newer agents.** None of Factory Droid, Kimi Code, OpenHands, Grok, Goose or Antigravity
  has been checked for a way to register the plugin's agent files as named sub-agents, so all six use the fallback.
- **The loop's own rules.** The hook has been seen at work in Claude Code only. By their documents, Copilot loads the
  same hook file and Codex and Cursor the ones their manifests name (Codex once you trust it); none was seen to fire.
  Devin, OpenHands, Grok, Goose and Antigravity get no hook: there the rules are checked only when the orchestrator agent
  runs `loop_gate.py`, as the skills tell it to.
- **Guardrails.** `guardrails/setup_guardrails.py` is run by a person, never by an agent. It arms Chock for Claude
  Code, Cursor and Copilot. The loop's gate hook ships for Claude Code and, as a hook file per agent, for the seven
  agents in the Other agents section, none of them witnessed.

**Other agents, 2026-12-13.** Three things were added for agents other than Claude Code: the gate as a pre-tool hook
for Copilot, Cursor, Codex, OpenCode, Factory Droid, Kimi Code and Gemini CLI; a reader for the session files of six
agents in `run_trace.py summary --file`; and one headless command, for Gemini CLI. Each is checked by unit tests, and
none has run inside the agent it names, so none is witnessed. Per agent, what each has, its tier and what is not done
are in [Other agents](https://github.com/open-coder-ai/engineering-loop/blob/main/docs/compatibility.md#other-agents-2026-12-13).

## Install
Claude Code (the other agents: see the table above):

In a terminal:

    claude plugin marketplace add open-coder-ai/engineering-loop
    claude plugin install engineering-loop@engineering-loop

Or, in Claude Code's message box, not in the terminal:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

To update, in a terminal, then restart Claude Code:

    claude plugin marketplace update engineering-loop
    claude plugin update engineering-loop@engineering-loop

To remove, in a terminal:

    claude plugin uninstall engineering-loop@engineering-loop

Needs: `git`, the GitHub CLI (`gh`) signed in, Python 3.9 or later and the repo's own toolchain. Chock is optional.

Repository rulesets for the default and project branches: [Installation](../../docs/installation.md#repository-rulesets-for-the-default-and-project-branches).

### Permissions to pre-approve

A session that cannot answer a permission prompt (`claude -p`, `dontAsk`, a scheduled run) is denied each call the
prompt would have asked about, and the run then stops or loops on refusals. The driver's item sessions get their rules
generated (`scripts/headless.json`); for a session you start yourself add these, in your own settings file or with
`--allowedTools`:

- Folders the session may read: the specs repo (`--add-dir <specs repo>`) and the plugin's folder, where the skills'
  templates are (`--add-dir <plugin folder>`; without it a session cannot read the settings template, which
  `check_settings.py template` then prints from a script).
- The plugin's scripts, which every skill runs by path (`python3`, or `python`, or `py -3`, as `rules` step 0 finds it):
  `Bash(python3 "<plugin folder>/skills/*/../../scripts/*.py" *)`. The `*` also spans `../`, so name each skill folder
  instead when you want the rule exact (`headless.json` has the exact form); the gate refuses unsafe use whatever you allow.
- The git forms the skills use, always with `git -C <folder>` for a folder that is not the session's own (a
  `cd <folder> && git ...` makes the app ask every time): `Bash(git -C * add *)`, `Bash(git -C * commit *)`,
  `Bash(git -C * push *)`, `Bash(git -C * pull *)`, `Bash(git -C * rev-parse *)`, `Bash(git ls-remote origin loop/*)`,
  `Bash(git merge-base *)`, `Bash(git merge --abort)` and `Bash(git merge origin/*)`.
- The read-only GitHub calls: `Bash(gh pr view *)`, `Bash(gh pr list *)`, `Bash(gh pr checks *)` and `Bash(gh run view *)`.

Nothing here lets a session merge, approve, force-push or push to the default branch: the gate refuses those.
