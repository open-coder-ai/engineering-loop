# Concepts

The words these pages use, each with the file that makes it true.

## The loop

| Term | Meaning |
| --- | --- |
| Orchestrator agent | Your main session. It runs the stages in order, starts the sub-agents, and checks every result itself instead of accepting a report |
| Stage | One of spec, plan, build, verify, ship. Each is a skill folder (`plugins/engineering-loop/skills/<stage>/SKILL.md`). A skill is instructions for the orchestrator, not an agent |
| Outer loop | The `run` skill: the stages in order, and back to plan then build when a requirement fails verification, at most twice |
| Inner loop | A stage's own cycle: start its agents, check what they return, send fixes back (at most two rounds in spec and plan, three per task in build), commit |
| Sub-agent | One of eleven agent files, each started in its own fresh session so no session checks its own work. Each file declares its tools, so a missing tool is the limit: four have no shell or write tools. The list is in the plugin README |
| Task | A unit of the plan. It carries a sizing block of facts; small tasks use a builder and a reviewer, full tasks a test author, an implementer and a reviewer |

## Records and repos

| Term | Meaning |
| --- | --- |
| Production repo | The repo being built. It gets code and tests on `loop/<nnn>-<slug>` branches, through a pull request, and nothing else |
| Specs repo | A separate repo you choose. It holds specs, plans, verify records, run summaries, the project's settings file and project folders |
| `spec.md`, `plan.md`, `verify.md` | The three records of a run. Every requirement has an ID; `check_coverage.py` checks the IDs appear in the plan |
| Tests lock | `tests-lock.json`: the sha256 of each task's test files. The agent that writes code cannot change them; a change needs a recorded reason and approver |
| Verify record | `verify.md` names the full commit verified, the sha256 of `spec.md` and of the tests lock. A new commit makes it stale |
| Run summary | `run-summary.md`: agent runs, findings, fix rounds, refusals and spend. Spend is the token count the tool reports, otherwise the summary says "unmeasured" |

## The gate

`loop_gate.py` refuses a commit, pull request or merge on a `loop/` branch that breaks one of five rules: tests
stay locked, loop files never enter the production repo, no code without a spec, verified before merge, and no
secret-named files. It runs in three layers:

1. As a hook in Claude Code. It reads the text of a Bash command before it runs, so it is a guard against
   mistakes, not a boundary. A PowerShell tool call on a `loop/` branch is refused unread, because the gate reads
   POSIX shell only. At plugin 0.12.7 the hook's matcher also lists Write and Edit, but the gate does not judge those calls (#82 is in review).
2. As optional git hooks a person installs (`loop_gate.py git-hooks install`), which judge what is really committed,
   merged and pushed.
3. As direct `check` calls the skills tell the orchestrator to run. Nothing forces an agent to run them.

The gate's known limits are in `plugins/engineering-loop/skills/rules/gate-layers.md`. Read them before relying on a
rule. A person merging the pull request is the final control.

## Check packs

A pack is a file of checks for one area a change touches: `api`, `ui`, `data`, `security`, `infra`,
`dependencies`, `docs`. `select_checks.py` picks packs from the plan and again from the real diff; an area the diff
touches that the plan did not declare is a finding. Packs name checks, not job titles.

## Project mode

| Term | Meaning |
| --- | --- |
| Project folder | `[specs repo]/[project]/project/`: brief, rules, decisions, backlog, preflight, human checks, optional design |
| Approval | `approval.json`: the sha256 of every reviewed file, written by a person with `check_backlog.py approve`. An edit afterwards needs a new approval |
| Preflight | Thirteen readiness checks (`preflight.py`) and the budget, time limit and commands the driver may use, all read from the approved `preflight.md` |
| Item | One backlog entry, run as the single-feature loop on its own `loop/` branch, ending `merged`, `failed` or `parked` |
| Driver | `project_run.py`: one fresh session per item; it checks each result against git, the verify record, the approval and the locked tests before it fast-forwards the project branch |
| Project branch | `project/<slug>`. Items land here by fast-forward. The default branch is untouched until one pull request |
| Parked, failed, blocked | Parked: needs a person. Failed: a check refused it. Blocked: it depends on a failed item |
| Final record | `project-verify.md`, checked by `project_verify.py check` against git and `status.json`. Some rows are self-reported; read it before merging |

## Merge policy

`merge_policy.py` prints `auto` only for an item into its project branch, and only when GitHub requires the named
check and the loop's own hooks are in place. Into the default branch it is always `pr-only`, and the gate refuses an
agent's merge there. In practice every run stops at a pull request.

## Guardrails and Chock

The loop's own five rules need nothing installed. Everything more general (secrets, destructive commands,
force-pushes, CI changes) is [Chock's](https://github.com/open-coder-ai/chock), at the repo level, the agent level,
both or neither, chosen by a person. See [Chock integration](chock-integration.md).
