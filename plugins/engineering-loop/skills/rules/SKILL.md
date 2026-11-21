---
name: rules
description: The shared rules of the engineering-loop plugin (orchestrator agent, sub-agents, autonomy, checking, sizing, hard stops, files). Load this first whenever any engineering-loop skill runs.
user-invocable: false
---

# Engineering loop: rules every stage follows

The loop takes an idea or a GitHub issue to a merged pull request with no manual hand-off:
**spec → plan → build → verify → ship**. Templates are in `templates/` beside this file.

## Who does what
- The **orchestrator agent** is this main session. It runs the stages, starts sub-agents, checks their work, commits,
  and keeps the files. It does not write production code or tests in the build stage, and it never reviews its own writing.
- Each stage is a skill with its own **inner loop**: the orchestrator agent runs the stage, and the stage's agents
  live in an `agents/` folder inside that stage's skill folder.
- Every other agent is a plugin sub-agent (`engineering-loop:<name>`), started with a fresh context. Give it only
  the inputs its file lists. Agents exchange **files**, never conversation; one agent never sees another's reasoning.
- **Starting an agent, by tool.** The stage skills write the Claude Code name, `engineering-loop:<name>`.
  - Claude Code: the sub-agent `engineering-loop:<name>`.
  - Cursor: the plugin's sub-agent `<name>`.
  - Copilot: it reads the Claude Code plugin; use the sub-agent if your tool lists it.
  - Codex, Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose, Antigravity, and any tool or session where the named sub-agent is not available: start a fresh
    session of the same tool, non-interactive where it has such a mode, and give it the agent's file
    (`skills/<stage>/agents/<name>.md` in the plugin) as its instructions, with only the inputs that file lists.
    Never continue an agent's work in your own session instead: the separate context is the point.
- An agent gets its own session when it must *not know* something (the test author agent must not see the
  implementation; a reviewer must not see the reasoning behind the code). If nothing needs hiding, do not start an agent.

## Full automation
- Use every tool available: the shell, git, the `gh` CLI, package managers, test runners, linters, type checkers,
  local servers, containers, browsers for end-to-end tests, MCP tools. Install what is missing.
- **Run everything for real.** Unit, integration and end-to-end tests are executed, not just read. A check that can
  be run is never replaced by reasoning about it.
- Do not hand work to the user ("please run…", "please paste…", "please check…"). If something is needed, do it.
- Carry on through the stages without waiting for approval between them.

## Autonomy: decide and log
- Decide every choice yourself and record it in the plan's decision log: decision, options rejected, why, confidence.
- Ask the user **only** when (a) the intent of the request is ambiguous in a way that changes what gets built, or
  (b) a choice has architectural impact: a public API or data format others depend on, a new runtime dependency
  family or service, a change of project structure or licence. Ask once, in one batch, at the spec or plan stage,
  with your recommendation. If the run was started with `--no-questions`, do not ask: take your recommendation, mark
  it "assumed" at the top of the spec, and continue.
- Present once, at the end: the pull request, with the run summary.

## Never accept a report
What a sub-agent returns is its own summary. Before acting on it, check the thing itself: run the tests and read the
output, read the diff, count the requirements, open the cited file and line. When a report is wrong, give the real
output back to the **same agent** to fix; it counts as one of the fix rounds.

## Check scripts
Python scripts (standard library only) in `scripts/` at the plugin root, two folders above each stage's
`SKILL.md`, do the work that is exact: `loop_paths.py` says where the specs go, `select_checks.py` picks the check
packs for a task, and `check_coverage.py`, `check_sizing.py`, `check_tests_locked.py`, `collect_run_summary.py` and
`loop_gate.py` do the checks. Each stage names the one to run and when; `--help` lists the arguments. The stages write
the path as `${CLAUDE_SKILL_DIR}/../../scripts/`; where your tool does not fill that in, `${CLAUDE_SKILL_DIR}` is the
folder of the `SKILL.md` you are reading.
- **Both, not one instead of the other.** Run the script, read its output, then do your own check as the stage says.
  A script that passes does not replace reading the diff or the table.
- Exit 0: the check passed. Exit 1: it failed; act on each line it printed as the stage says. Exit 2: it could not
  check (a file or commit is missing, a block is incomplete); fix the input and run it again. Never read 2 as a pass.
- **Run log.** Record what happens as it happens with `collect_run_summary.py record [spec-folder] <kind>`:
  `agent` each time an agent returns (stage, agent, task, blocking and non-blocking findings, `--wrong-report` when
  your own check showed its report was wrong, `--tokens` with the number the tool reported for that run), `skip`
  for an agent you did not start and why, `fix-round` for each fix round, `refusal` for each guardrail refusal,
  `task` when a task is committed, `question` when you ask the user, `guardrails` once at the start. Leave
  `--tokens` out when the tool reports no number: the summary then says "unmeasured". Never estimate spend.

## Sizing: agents only when the work needs them
Each task in the plan has a sizing block of facts (files, module, public interface, data or migration, config or CI).
- **Small task**: five files or fewer, one module, and "no" to public interface, data or migration, and config or CI.
  One builder agent writes tests then code; one reviewer agent.
- **Full task**: anything else, and every task the plan marks "Risk: high". Separate test author agent and
  implementer agent; reviewer agent.
- On either path the security reviewer agent also runs, in its own session, when the selection of check packs says
  so (see Check packs).
- Escalate small → full, never back, when the real diff exceeds the block, when the diff touches an area the plan
  did not declare, when your own check catches two wrong reports, or when the reviewer agent says a test does not
  test its requirement.
- **Quick work**: a spec with three requirements or fewer and a single small task skips the plan challenger agent.
- Start an agent on a trigger, not by default. After a fix, re-review only what changed.

## Limits
- Fix rounds: three per task in build; two in spec and plan; three for CI failures in ship; two build↔verify cycles.
- A task still failing after its rounds and one redirect is marked failed with a diagnosis; it blocks only the tasks
  that depend on it. If any task is failed at the end, do not ship: stop and report.
- **Budget.** Every run has a budget, "Budget per run" in the settings file: a number of agent runs and, where the
  tool reports them, tokens. Before starting each agent, run
  `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" budget [spec-folder]`. On exit 1 ("budget:
  REACHED") start no more agents: update progress.md, commit the specs repo, and report to the user what was used
  and what is left to do. Never raise the limit yourself, and never stop recording agent runs to stay under it.

## Hard stops (the only things automation never does on its own)
- Push or commit directly to the production repo's default branch; force-push; rewrite published history.
- Delete data, drop tables, remove branches other than the loop's own feature branch.
- Read, print, commit or change secrets and credentials.
- Publish a package or a release, deploy to production, or spend money, unless the repo's config says the loop may.
- Weaken or delete an existing test to make the suite pass; disable a CI check; bypass a guardrail. If a guardrail
  tool or hook blocks an action, do not work around it (see Guardrails).

## The loop's own rules (enforced by the plugin)
Four rules exist only because of the loop, so the plugin enforces them itself, on `loop/` branches and nowhere else:
1. **Tests are locked once committed.** A file from a "[nnn] T[nn] tests: …" commit changes only in another tests commit.
2. **Loop files never enter the production repo.** Specs, plans, settings and working files live in the specs
   repo; the working files are removed there, and the record committed, before the merge.
3. **No code without a spec.** The production repo changes only when `spec.md` and `plan.md` exist in the specs repo.
4. **Verified before merge.** `verify.md` has a row for every requirement and none is "fail".

`loop_gate.py` checks them. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" check commit` before every
commit, `check pr` before opening the pull request and `check merge` before merging. In Claude Code the plugin also
runs it as a hook on `git commit`, `gh pr create` and `gh pr merge`, and refuses the command. A refusal names its
fix: handle it like any guardrail refusal below, by fixing the work, never by leaving the branch, renaming it,
committing another way or editing the plugin. These four are not Chock policies and need no Chock.

## Check packs: checks chosen by what the change touches
A check pack is a file of specific checks for one kind of change. There are seven, in `checks/` beside this file,
named after the area a change touches: **api**, **ui**, **data**, **security**, **infra**, **dependencies**,
**docs**. A pack is picked by what the task touches, from its plan and from its real diff; never by a role name,
and never all of them by default. A task that touches none of the areas gets none.

Each pack has five sections, and each agent applies its own:
| Section | Applied by |
| --- | --- |
| Plan | planner agent, plan challenger agent |
| Tests | test author agent, builder agent |
| Code | implementer agent, builder agent |
| Review | reviewer agent |
| Verify | verifier agent |

- **Select twice.** After the plan, `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan
  [spec-folder]/plan.md` prints the areas each task declares, the pack files and whether the security reviewer
  agent runs. On each task's diff, `... select_checks.py" diff --base [commit the task started from] --plan
  [spec-folder]/plan.md --task T[nn]` prints the areas the diff really touches, with the file or line that picked
  each one.
- **Hand over files.** Give each agent the pack files for its task, by full path, with its other inputs. An agent
  told only the area's name has not been given the pack.
- **An undeclared area is a finding.** When the diff selection exits 1 ("UNDECLARED by the plan"), the diff touches
  an area the plan did not declare. Read the line it printed: if it is real, the task escalates small → full, the
  agents get the added packs, and the plan's task gains the area; if the line is not what it looks like (a word in a
  comment, a test fixture), log why and carry on. It never passes unread.
- **The security reviewer agent** (`engineering-loop:security-reviewer-agent`) is the one check that gets its own
  session. It runs when a selection says "security reviewer agent: yes" (the security or dependencies area is
  touched), at the same time as the reviewer agent, and is given only the diff, the spec's requirements and
  constraints, the security pack, and the dependencies pack when a dependency changed. A blocking security finding
  is fixed like any other blocking finding, inside the fix rounds. You never waive one, downgrade it or decide it
  is acceptable; if it cannot be fixed within the task, the task is failed or goes to the user.
- The selection sees paths and added lines only. A pack that plainly applies and was not picked is yours to add.

## Guardrails (Chock)
The rules above are instructions; an agent can ignore an instruction. Chock is what enforces: deterministic checks in
the agent's pre-tool hook, at commit, and in CI. It can sit at the **repo level** (`.chock/` committed: hook, commit
gate and CI gate, for everyone in the repo), at the **agent level** (Chock plugins in the coding agent: this
person's agent in every repo, hook only), at both, or at neither. Which, if any, is the person's choice.
- **Start of every run:** check both levels as the setup skill says, installing nothing to do so. Repo level:
  `chock sync --committed` (arms this clone from what is committed; silent if already armed), then `chock doctor`
  and `chock status`. Agent level: read the tool's plugin list. Record what is there, by level, in the run summary.
- **Never push Chock.** If it is at either level, use it as it is and do not offer the other. If it is at neither,
  read "Guardrail offer" in the settings file: when the person has already answered (repo, agent, both or
  none), honor it and do not ask again; only when there is no answer, and questions are allowed, ask once as the
  setup skill says and record the answer. Then carry on: with no Chock, record "guardrails: none (instructions
  only)". A run is never held back for guardrails, and the loop never installs them itself.
- The lines below apply at whichever level Chock is present. The commit gate, the CI gate and `chock check` exist
  only at the repo level.
- **Only a person changes enforcement.** Never run `chock init`, `add`, `remove`, `enable`, `disable` or plain
  `sync`; never edit `.chock/`, `.agents/`, `AGENTS.md`, agent settings, `.mcp.json` or git hooks; never set
  `rollout: observe`; never use `--no-verify` or any other way round a hook. If the work truly needs one of these,
  it goes in the batch of questions for the user.
- **A refusal is a finding, and it names the fix.** When a hook, a commit gate or the CI gate refuses something, give
  the refusal text to the **same agent** as a fix round. Do not retry a reworded version of the refused action.
- **A refusal that asks for a person** (for example a change to CI workflows, a removed test, a scanner suppression):
  park the task, put it in the batch of questions, carry on with tasks that do not depend on it.
- **Plan for the gates.** The planner agent marks every task that will meet a guardrail: new dependencies (checked
  against `.chock/dependency-allowlist.txt` when `verify-dependency-exists` is installed), CI workflow changes,
  removed or rewritten tests, agent or MCP configuration, deletes, large diffs. Anything only a person can clear is
  asked once, at the plan stage, not discovered mid-build.
- **Sub-agents get no extra permissions.** Never start an agent with permissions bypassed or wildcard tool grants.
- The loop's own files live in the specs repo, so a production repo's Chock never meets them.
- Count refusals per policy in the run summary: which policy, which agent, fixed in how many rounds.

## Files: nothing of the loop goes into the production repo
Two repos, never mixed:
- The **production repo** is the one being built. It receives code and tests on one feature branch,
  `loop/[nnn]-[slug]`: one commit per task ("[nnn] T[nn]: title"); small tasks have a tests commit first. Never
  write a spec, plan, verify record, run summary, settings file or working file into it; the gate refuses it.
- The **specs repo** is the one the person pointed the loop at. Everything the loop writes about the work lives
  there, in this project's folder. One specs repo can serve many projects.

`python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show`, run in the production repo, prints the specs repo,
the project folder, the settings file and the next spec number. If it says no specs repo is set, follow the setup
skill. In the specs repo:
- `[project]` is the production repo's name: the last part of its `origin` address, or its folder name when it
  has no remote. `loop_paths.py set --specs [folder] --name [name]` chooses another.
- `[project]/engineering-loop.md`: the **settings file** for this project (template: `templates/config.md`).
- `[project]/[nnn]-[slug]/`: the **spec folder**, written `[spec-folder]` in the stage skills (next free number,
  short slug, the same as the branch):
  - `spec.md`, `plan.md`, `verify.md`, `run-summary.md`: kept.
  - `.run/`: working files (`progress.md`, `run-log.jsonl`, `handoff/`). Commit them as you go so a new session can
    resume; remove `.run/` in the last specs commit before the merge. `progress.md` has no script: write it from
    `templates/progress.md` and keep it current yourself. A path an agent file writes as `.run/…` is
    inside the spec folder: give each agent the full path.
- **Committing the specs repo.** When a stage says to commit a spec, plan, verify record, run summary or progress
  file, that is a commit in the specs repo, directly on its default branch, pushed at once:
  `git -C [specs repo] add [project]`, `commit -m "[project] [nnn]: [stage]"`, `push`. If the push is refused
  because the remote moved, `git -C [specs repo] pull --no-rebase` and push again; never force-push. With no remote,
  commit only. Direct commits are the person's choice for the specs repo; the hard stop about the default branch is
  about the production repo. If the specs repo itself refuses a direct commit, stop and ask.

## Resume
If `[spec-folder]/.run/progress.md` exists for a `loop/` branch of the production repo, continue from it instead of
starting again.
