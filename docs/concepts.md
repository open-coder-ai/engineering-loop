# Concepts

The words these pages use, each with the file that makes it true.

## A run

| Term | Meaning |
| --- | --- |
| Run | What `/engineering-loop:run <request>` does: one command, `lean_step.py next`, prints each step, with no brief to approve; it asks once to set up, and later only when something needs your word |
| Points | Every sentence of your request, word for word, in `points.md`; a sentence in no point is said and asked for |
| Who builds | A small task (at most 3 points and 5 files; nothing others build on, no stored data, security or packages) goes to the small model, the rest to the middle one (in Claude Code; a session that already runs that model, and any other agent, builds itself) |
| Facts | What a program finds in a clean copy: the old tests as they stood before, new tests red without the change and green with it, files nobody named, secrets, new packages |
| End block | Each point as *done, shown by* a test, *not shown* or *not done*, written from the facts into the pull request |
| Full path | Spec, plan, build, verify, ship with more agents and a brief you approve; `--full`. The next table describes it |

## The loop

| Term | Meaning |
| --- | --- |
| Orchestrator agent | Your main session. It runs the stages in order, starts the sub-agents, and checks every result itself instead of accepting a report |
| Stage | One of spec, plan, build, verify, ship. Each is a skill folder (`plugins/engineering-loop/skills/<stage>/SKILL.md`). A skill is instructions for the orchestrator, not an agent |
| Outer loop | The `run` skill on the full path: the stages in order, and back to plan then build when a requirement fails verification: at most 2 verify cycles, so a fail returns to plan at most once |
| Inner loop | A stage's own cycle: start its agents, check what they return, send fixes back (at most two rounds in spec and plan, three per task in build), commit |
| Sub-agent | One of 17 agent files, each started in its own fresh session so no session checks its own work. Each file declares its tools, so a missing tool is the limit: seven have no shell or write tools. The list is in the plugin README |
| Task | A unit of the plan. It carries a sizing block of facts; on the full path, small tasks use a builder and a reviewer, full tasks a test author, an implementer and a reviewer |

## Records and repos

| Term | Meaning |
| --- | --- |
| Production repo | The repo being built. It gets code and tests on `loop/<nnn>-<slug>` branches, through a pull request; the gate refuses loop files in it |
| Specs repo | A separate repo you choose. It holds specs, plans, verify records, run summaries, the project's settings file and project folders |
| `spec.md`, `plan.md`, `verify.md` | The three records of a run. Every requirement has an ID; `check_coverage.py` checks the IDs appear in the plan |
| Tests lock | `tests-lock.json`: the sha256 of each task's test files. The gate refuses an agent's write to them that it sees; a change needs a recorded reason and approver |
| Verify record | `verify.md` names the full commit verified, the sha256 of `spec.md` and of the tests lock. A new commit makes it stale. `verify_record.py seal` binds the verifier's table into the stamp line, so an edited, added or deleted row, and a record with no seal (one written before the seal existed), are refused until a fresh verifier agent has verified again and the record is sealed |
| Run summary | `run-summary.md`: agent runs, findings, fix rounds, refusals and spend. Spend is the token count the tool reports, otherwise the summary says "unmeasured" |

## The gate

`loop_gate.py` refuses a commit, pull request or merge on a `loop/` branch that breaks one of five rules: tests
stay locked, loop files never enter the production repo, no code without a spec, verified before merge, and no
secret-named files. A run without `--full` has no spec, tests lock or verify record: the program's facts on the
exact tree stand in their place. It runs in three layers:

1. As a hook in Claude Code. It reads the text of a Bash command before it runs, so it is a guard against
   mistakes, not a boundary. When python runs the gate, a PowerShell tool call on any branch of a production repo the
   loop knows, or in a dry run, is refused unread, because the gate reads POSIX shell only; elsewhere it passes.
   With no python, the hook refuses only on a `loop/` branch. The hook also matches
   Write, Edit, MultiEdit and NotebookEdit calls and judges them by path: it refuses an agent's write to the loop's own state files (see below) and passes any other file unread.
   A tool the matcher does not name is not seen. In a production repo the loop knows it also refuses, from any
   branch, a `git push` that forces or deletes: `-f`, `--force*`, `--mirror`, `--prune`, `--delete`, a `+` refspec or
   a `:branch` refspec.
2. As optional git hooks a person installs (`loop_gate.py git-hooks install`), which judge what is really committed,
   merged and pushed.
3. As direct `check` calls the skills tell the orchestrator to run. Nothing forces an agent to run them.

The loop's own state files are `status.json`, `status.md`, `approval.json`, `tests-lock.json`, a spec folder's
`item.json` and `.run/run-log.jsonl`, the steps' hash record, the specs repo's `engineering-loop.md` and
`.production-key`, and the record in the loop's home of the close-review findings a person accepted. The gate matches a name by case, with trailing dots and spaces dropped, and through a symbolic
link or an existing hard link, but not through an 8.3 short name such as `STATUS~1.JSO`. What it does not see, the
steps' hash record catches as a second layer: `status.json`, `status.md` or the project `tests-lock.json` changed
outside a step stops the project (`project_run.py accept` records a deliberate hand edit). Within one step the
step compares the files with the hashes it holds in memory, so a record rewritten or deleted under it stops the project
too; at `resume` a missing record, a lower total or another approval in `status.json` stops it. The record lives in
the loop home, which your own programs (an item's tests included) can write: one that rewrites the files, the record
and its anchors together between two steps is not caught.

The gate's known limits are in [`gate-layers.md`](gate-layers.md). Read them before relying on a
rule. A person merging the pull request is the final control.

## Check packs

A pack is a file of checks for one area a change touches: `api`, `ui`, `data`, `security`, `infra`,
`dependencies`, `docs`, `ai`. `select_checks.py` picks packs from the plan and again from the real diff; an area the diff
touches that the plan did not declare is a finding. Packs name checks, not job titles.

## Project mode

| Term | Meaning |
| --- | --- |
| Split | `[specs repo]/[project]/[split]/`: `brief.md`, `rules.md`, `decisions.md`, `preflight.md`, `human-checks.md`, an optional `design.md`, and a folder for each feature holding its `feature.md`. A project folder from before splits (`[project]/project/`, with `backlog.md` and items `W001`) still runs. When there is a `design.md` and a feature names screens, the feature's session reads those screens in `design.md` before it writes the spec |
| Stack and where it runs | Intake settles the stack, after the requirements and the design, part by part in `decisions.md`, and records where the project runs and how it ships in its `## Runs on` section: one row per environment (hosting, stored data, how it is deployed, how it is rolled back, who deploys), or one `none: [reason]` line. The runs-on reviewer agent reads the section at intake and blocks a row with a cell that is empty, wholly a `[bracketed placeholder]`, or exactly `TBD`, `TODO`, `?` or `-`, a deployer that is none of `person (H..)`, `CI on merge ([workflow name])` and `none ([reason])`, or an unknown human check, and only when the section is there; no code refuses it. It is a record: the loop deploys nothing |
| Approval | `approval.json`: the sha256 of every reviewed file, written by a person with `check_backlog.py approve`, once for the split and once for each feature named with `--features`. An edit afterwards needs a new approval |
| Preflight | Thirteen readiness checks (`preflight.py`) and the budget, time limit and commands a step may use, all read from the approved `preflight.md` |
| Feature | One `feature.md`, run as the single-feature loop on its own `loop/<feature>` branch, ending `merged`, `failed` or `parked`. In a folder from before splits it is an item |
| Lead agent | The `project-lead` skill, in your session: it decides which item runs next, runs one step at a time and talks to you; it never moves the project branch itself |
| Run step | `project_step.py run --feature` (`--item` before splits): one fresh session for one feature; it checks the result against git, the verify record, the approval and the locked tests before it fast-forwards the project branch. The other steps are `start`, `tip`, `resume` and `finish`, and `reopen`, a person's step that lets a finished split take runs again |
| Project branch | `project/<split>`. Features land here by fast-forward. The default branch is untouched until one pull request |
| Parked, failed, blocked | Parked: needs a person. Failed: a check refused it. Blocked: it depends on a failed item |
| Final record | `project-verify.md`, checked by `project_verify.py check` against git and `status.json`. Some rows are self-reported; read it before merging |

## Guardrail scan

`guard_scan.py` scans a git range, base to head, with guardrail packs from an index, and prints only what the change
adds. There is one pack, `loop-basics`, with eight checks: a credential pattern, a use of the fixture marker, a
secret-named file, an unpinned CI action, an install script, a lockfile changed without its manifest, an invisible
character and an unconditional test skip. A line in a test file holding `guard-scan: fixture` (or a file with
`guard-scan: fixture-file` in its first five lines) is not reported as a credential, only in a test file by the rules
in `guardrails/data/fixtures.json`, and every use is itself listed as a finding.

**The run step runs it at merge.** After an item's session and the run step's own checks, and before it fast-forwards the
project branch, the run step scans each commit of the item, oldest first, and the range as a whole, from the plugin's
own directory with the plugin's own pack index (pinned by its sha256), in a scrubbed environment. The pass has 300
seconds and at most 200 commits. The build and verify skills also run the scan on the task's diff with the packs the
preflight chose, advisory only: a `blocking:` row goes to a fix round, a `non-blocking:` row is only listed; a `Packs: none` item skips that step.
The enforcement is the pass at merge. A person can still run it in their own terminal.
The preflight line `Guard scan: report | enforce | off` (`report` when the line is absent) decides what a result does:

| Mode | A blocker finding | A file or submodule the scan did not read | The scan did not run (timeout, exit 2, crash, bad output, missing script, too many commits) |
| --- | --- | --- | --- |
| `report` | Listed as "would block"; the item merges | Listed; the item merges | The item merges and every record says `guard scan: not run` and why. With `Guard scan required: yes` the item is parked |
| `enforce` | The item is parked, with the finding as the reason | The item is parked | The item is parked, whatever `Guard scan required` says |
| `off` | No scan; the records say `guard scan: off (preflight)` | | |

Which packs run is chosen at intake. The intake skill reads `guardrails/packs.json`, proposes each pack whose
`propose_when` words fit the brief, and the person confirms. The choice is the optional `· Packs: id, id` segment of the
preflight's `Guardrails:` line (`Policies:` stays Chock's). With no segment every pack runs; with `Packs: none` no scan
runs and the records say `guardrails: no packs chosen`, not that a scan was clean; an id not in the index, `none` mixed
with ids, `Guard scan required: yes` with `Packs: none`, and a near-miss spelling (`packs:`, `Packs :`, a bare `Packs:` line) are
refused, where the segment would otherwise be ignored.
`preflight.md` is in the approval hash, so a change after approval fails `verify-approval`. The hook's own refusals are
listed in `guardrails/prevent.json` as the "prevent" pack. It is always on and never in `Packs:`; a test keeps the list
equal to the gate-tier rows of `never_rules.json`.

One check, `supply-chain/lockfile-without-manifest`, is judged on the whole range, because one commit may hold half of a correct change. Every other check is judged per commit, so a secret added in one commit and removed in the next is
still found, and each finding names the commit that added it. An empty range is recorded as `guard scan: skipped (no
commits in range)`. Fixture-marker uses never block; each is listed in the project record under its own heading, and
the merge of the final pull request is their approval. status.json (`guard_scan` under each item), status.md, each
item's `run-summary.md` and the project record carry the mode, packs, commits scanned, plugin version, index and data
hashes, counts and findings, and `project_verify.py check` refuses a record or run summary that differs from what
status.json makes. Its known limits (encoded secrets, a line scan of workflow files) are in
`plugins/engineering-loop/guardrails/data/SOURCES.md`; see also the limits in the Reference.

## Merge policy

Into the default branch the gate refuses an agent's merge. In practice every run stops at a pull request, and a
person merges it.

## Guardrails and Chock

The loop's own five rules need nothing installed. Everything more general (secrets, destructive commands,
CI changes) is [Chock's](https://github.com/open-coder-ai/chock), at the repo level, the agent level,
both or neither, chosen by a person. See [Chock integration](chock-integration.md).
