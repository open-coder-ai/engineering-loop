# Open Coder Engineering Loop

A coding-agent plugin for personal projects: one command takes an idea or a GitHub issue to a merged pull request.
Built for Claude Code; the same skills and agent files are packaged for ten more agents: Cursor, Copilot, Codex,
Devin, Factory Droid, Kimi Code, OpenHands, Grok, Goose and Antigravity (see
"Supported agents" for what has and has not been tested).

    /engineering-loop:run add rate limiting to the public API
    /engineering-loop:run #42 --pr-only

**spec → plan → build → verify → ship**, run by an orchestrator agent (your main session) that starts independent
sub-agents, each in its own fresh session, so no session checks its own work.

There is one orchestrator agent and two levels of loop. The **outer loop** is the `run` skill: it takes the
orchestrator agent through the stages in order, and back from verify to build when a requirement fails. Each stage
is an **inner loop**, run by that stage's own skill: start the stage's agents, check what they return yourself,
send fixes back, commit. A skill is never an agent; it is the set of instructions the same orchestrator agent
follows at that point, which is also why a stage can be run on its own.

<p><img src="../../docs/assets/engineering-loop.png" alt="How the engineering loop works: one outer loop, and an inner loop in every stage. You give the orchestrator agent, your main session, an idea or an issue number. It is the same session for the whole run. In the outer loop, drawn as a coloured line, the run skill takes it through five stages in order: spec, plan, build, verify and ship. Each stage is an inner loop, drawn as a dashed band and run by that stage's own skill: the orchestrator agent starts the stage's agents, checks what they return itself and sends fixes back, at most two rounds in spec and plan and three per task in build. Each stage starts its own agents in fresh sessions: the spec critic agent; the explorer, planner and plan challenger agents; the test author, implementer and reviewer agents for a full task or the builder and reviewer agents for a small one, plus the security reviewer agent when the security or dependencies area is touched; the verifier agent; and the implementer agent for CI fixes. The orchestrator agent checks every result itself. It commits spec.md, plan.md and verify.md to a separate specs repo, and code and tests, one commit per task, to the production repo, where it then opens the pull request, which merges when CI is green. A failed verify goes back to build, at most twice. Hollow diamonds mark check scripts; filled diamonds mark the plugin's own gate, before each commit, before the pull request and before the merge." width="100%"></p>

| Stage | Command | Agents the orchestrator agent starts | Output |
| --- | --- | --- | --- |
| Setup (once per repo) | `/engineering-loop:setup` | none | where the specs go, the settings file, guardrails found or offered once |
| Spec | `/engineering-loop:spec` | spec critic agent | `spec.md`, in the specs repo |
| Plan | `/engineering-loop:plan` | explorer agent, planner agent, plan challenger agent | `plan.md` |
| Build | `/engineering-loop:build` | small task: builder agent, reviewer agent. Full task: test author agent, implementer agent, reviewer agent. Either: security reviewer agent, when the security or dependencies area is touched | one commit per task |
| Verify | `/engineering-loop:verify` | verifier agent | `verify.md` |
| Ship | `/engineering-loop:ship` | implementer agent (CI fixes) | pull request, merged when green |
| Retro | `/engineering-loop:retro` | none | findings per agent across recent runs |

## Two repos: nothing of the loop goes into the production repo
The loop writes to two places and never mixes them.

| Repo | What goes there |
| --- | --- |
| **Production repo**, the one being built | code and tests only, on the branch `loop/[nnn]-[slug]`, then a pull request |
| **Specs repo**, the one you point the loop at | every spec, plan, verify record and run summary, the working files of a run, and the project's settings file |

- One specs repo can serve many projects. Each gets a folder named after its production repo:
  `[specs repo]/[project]/engineering-loop.md` for the settings and `[specs repo]/[project]/[nnn]-[slug]/` per spec.
- Setup asks once which repo to use (a clone's folder, or `owner/name` to clone). You can also pass
  `--specs <folder>` to `/engineering-loop:run`, or set `ENGINEERING_LOOP_SPECS`. If you name none, the loop uses a
  local one at `~/.engineering-loop/specs`, which has no remote and exists only on that machine.
- The link from a production repo to its specs repo is kept in your own folder (`~/.engineering-loop/repos.json`),
  in neither repo.
- The loop commits to the specs repo directly on its default branch as it goes, and pushes. The production repo is
  only ever changed through a pull request.
- The pull request links to its spec folder; a spec, plan or settings file found in the production repo is refused.

## Layout
Each stage is one skill folder holding its own inner loop: the stage's instructions for the orchestrator agent, and
the agents that stage starts.

```
skills/
  run/      SKILL.md                      the outer loop: runs the stages in order
  rules/    SKILL.md  templates/  checks/ rules, file templates and check packs shared by every stage
  setup/    SKILL.md
  spec/     SKILL.md  agents/ spec-critic-agent.md
  plan/     SKILL.md  agents/ explorer-agent.md  planner-agent.md  plan-challenger-agent.md
  build/    SKILL.md  agents/ test-author-agent.md  implementer-agent.md  builder-agent.md  reviewer-agent.md
                              security-reviewer-agent.md
  verify/   SKILL.md  agents/ verifier-agent.md
  ship/     SKILL.md                      borrows the implementer agent from build
  retro/    SKILL.md
scripts/    loop_paths.py  check_coverage.py  check_sizing.py  check_tests_locked.py  select_checks.py
            collect_run_summary.py  loop_gate.py
hooks/      claude-hooks.json             runs loop_gate.py before git commit, gh pr create and gh pr merge
```
`plugin.json` lists the agent files so Claude Code registers them as sub-agents.

## Check scripts
Checks that are exact are done by a script (Python, standard library only), and the orchestrator agent still reads
the result and does its own check: both, not one instead of the other.

| Script | What it checks | Run in |
| --- | --- | --- |
| `check_coverage.py` | every requirement ID in `spec.md` is in `plan.md`'s coverage table with identical wording, and in `verify.md` | plan, verify |
| `check_sizing.py` | a task's real diff against its sizing block: file count, module, public interface, data or migration, config or CI | build |
| `check_tests_locked.py` | test files unchanged since the tests commit (small task) or since they were handed over (full task) | build |
| `select_checks.py` | picks the check packs for a task: from the plan, and again from the task's real diff; an area the diff touches that the plan did not declare is a finding (see "Check packs") | plan, build, verify |
| `collect_run_summary.py` | records agent runs, findings, fix rounds, guardrail refusals and spend as they happen, and writes `run-summary.md`; `budget` compares the run so far with its budget | every stage, ship; `budget` before each agent is started |
| `loop_paths.py` | not a check: prints where this production repo's specs go (specs repo, project folder, settings file, next spec number) and saves the link | setup, start of every run |
| `loop_gate.py` | the loop's own four rules (see "Rules the loop enforces itself") | before every commit, pull request and merge; also a hook in Claude Code |

Each exits 0 when the check passes, 1 when it fails and 2 when it could not check. `check_sizing.py` judges public
interface, data and config changes by file path only (patterns in `scripts/sizing_patterns.json`); a change inside
an ordinary source file is left to the orchestrator agent's reading of the diff. Spend is the token count the tool
reports for each agent run; where it reports none the summary says "unmeasured".

## Check packs: checks chosen by what the change touches
A check pack is a file of specific checks for one kind of change. It holds no persona and no biography: nothing in
it says who the agent is, only what must be stated, tested, written, flagged and shown. There are seven, one per
area a change can touch, in `skills/rules/checks/`.

| Area | A task gets this pack when it touches |
| --- | --- |
| `api` | something another program or module calls: an endpoint, a public function or command, an interface description file; or the sizing block says "public interface: yes" |
| `ui` | what a person sees or operates: pages, components, views, styles, templates |
| `data` | stored data: a schema, a migration, SQL; or the sizing block says "data or migration: yes" |
| `security` | sign-in or permissions, secrets, cryptography, or outside input reaching a query, command, path or template |
| `infra` | how the project is built, tested, configured or deployed: CI workflows, build and container files; or the sizing block says "config or CI: yes" |
| `dependencies` | a manifest or lockfile: a library, tool or base image added, removed or changed |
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
- from the task's real diff: the paths that changed, plus a short list of signals in the lines the diff adds, for
  `security` (for example `os.system(`, `shell=True`, `password`) and `data` (for example `DROP TABLE`).

It prints each area, why it was picked, and the pack file. An area the diff touches that the plan did not declare
is a finding: the script exits 1 and names it. A plain change picks no pack and costs nothing extra.

**The security reviewer agent** is the tenth agent and the only session this adds. It is read-only, runs in its
own session beside the reviewer agent, and is started only when the `security` or `dependencies` area is touched.
It is given the diff, the spec's requirements and constraints and the security pack (the dependencies pack too,
when a dependency changed); it does not see the plan's reasoning, the implementation notes or the other review.

**What changed in the other nine agents.** The spec critic agent has a list of answers a plan cannot start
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
Four rules exist only because of the loop, so they ship with the plugin and need nothing else installed. They apply
on `loop/` branches only; on any other branch the plugin says and does nothing.

| Rule | Refused |
| --- | --- |
| Tests are locked once committed | a commit, pull request or merge where a file from a "[nnn] T[nn] tests: …" commit no longer matches it |
| Loop files never enter the production repo | a commit, pull request or merge that puts a spec, plan, verify record, run summary, settings file or working file in the production repo; and a merge while the working files are still in the specs repo or its record is not committed |
| No code without a spec | a commit, pull request or merge that changes the production repo with no `spec.md` and `plan.md` in the specs repo |
| Verified before merge | a merge where `verify.md` is missing, lacks a requirement, or has a "fail" |

`scripts/loop_gate.py` does the checking. The orchestrator agent runs it before each commit, pull request and merge
in every tool. In Claude Code it also runs as a plugin hook on `git commit`, `gh pr create` and `gh pr merge` and
refuses the command (seen refusing a commit, and staying silent on a non-loop branch, in Claude Code 2.1.330).
It is a hook in the agent, not a commit or CI gate: it judges the shell commands the agent runs, in the repo the
agent is working in, and a commit made outside the agent is not checked.

Everything else, general safety such as secrets, destructive commands and force-pushes, is Chock's, and optional.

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
(`python guardrails/setup_guardrails.py` from this repo), agent level is a plugin install in your agent. With no
Chock the loop still runs on its own rules. See `docs/chock-integration.md`.

## What it keeps from the work loop
- Maker and checker are never the same session; agents pass files, not conversation.
- Tests first; the agent that writes code cannot change the tests.
- The orchestrator agent never accepts a report: it runs the tests and reads the diff itself.
- Agents decide and log every decision; you are asked only about ambiguous intent or architectural impact, once.
- Small tasks use fewer agents, chosen from a sizing block of facts; escalation is upward only.
- Every requirement is verified by an agent that took no part in the build.

## What it drops
Regulated-environment stages and guardrails: attestation, bank checks, standards repos, tiers, the crew and cell
hand-over, estimates as commitments, Jira, Artifactory, a second human approver, and the "cannot execute" limits.
Here every test is really run, CI is watched and fixed, and the pull request merges on green.

## Settings
The first run writes the project's settings file, `engineering-loop.md`, in its folder in the specs repo, from what
it finds in the production repo (test commands, default branch, CI).
Set `Merge policy: pr-only` there, or pass `--pr-only`, to stop at an open pull request.
`Budget per run` there sets how many agent runs, and optionally how many tokens, one run may use; the default is 80
agent runs and no token limit. When either is reached the run stops and reports; it does not raise its own budget.
The agent-run count is the dependable one: a token count exists only where the tool reports it.
Pass `--no-questions` to never be asked anything; assumptions are listed at the top of the spec.

## Hard stops
The loop never pushes to the production repo's default branch directly, force-pushes, deletes data, touches secrets, weakens tests,
disables CI checks, bypasses a guardrail tool such as Chock, or publishes, releases or deploys unless
the settings file allows it.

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

**Only Claude Code has been installed and tried. The loop has not yet completed a run in any agent. The other ten
have never been installed.**

| Agent | Manifest | Sub-agents | Install | Tested |
| --- | --- | --- | --- | --- |
| Claude Code | `.claude-plugin/plugin.json`, repo `.claude-plugin/marketplace.json` | named sub-agents, from the files `plugin.json` lists | `/plugin marketplace add open-coder-ai/engineering-loop` then `/plugin install engineering-loop@engineering-loop` | `claude plugin validate` passes; loop not yet run |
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

Known gaps in the ten untested agents:
- **Sub-agents.** Copilot uses the Claude Code package as it is, skills and agent files alike; whether it registers
  agents that the manifest lists as files inside the stage folders has not been seen. Devin loads them only from a
  root `agents/` folder and Codex takes them as TOML outside any plugin. Wherever a named sub-agent is not
  available the orchestrator agent starts a fresh session with the agent's file, as the rules skill says. How well
  each tool does that is not tested.
- **Agent frontmatter.** The files use Claude Code's `tools` and `model` fields (`inherit`, `haiku`). Cursor has no
  `tools` field, and no tool but Claude Code has been seen to accept these model names.
- **Command names.** Commands are written `/engineering-loop:run`. Cursor shows skills without the plugin name
  (`/run`, `/plan`), which may clash with its own commands; Codex lists them under `/skills`.
- **Script paths.** The stage skills use `${CLAUDE_SKILL_DIR}`, which only Claude Code fills in; the rules skill tells
  other tools what it stands for.
- **Antigravity and Goose are built, not read in place.** Antigravity reads only a root `plugin.json` in its own
  format and does not load Claude Code plugins, and that file would be picked up by Copilot ahead of the Claude Code
  manifest. Goose discovers a local plugin only as a folder under `~/.agents/plugins/`. So the repo carries no files
  for either: the build command copies the skills and scripts into a folder in the layout the agent wants. Build
  again after updating the plugin.
- **Sub-agents in the six newer agents.** None of Factory Droid, Kimi Code, OpenHands, Grok, Goose or Antigravity
  has been checked for a way to register the plugin's agent files as named sub-agents, so all six use the fallback.
- **The loop's own rules.** The hook is wired for Claude Code only. Each of the other agents has its own hook
  format and its own way of refusing a call, which the gate does not speak. Copilot reads the same package, so it may run
  the hook too; that has not been seen. In every other agent the rules are checked only when the orchestrator
  agent runs `loop_gate.py`, as the skills tell it to.
- **Guardrails.** `guardrails/setup_guardrails.py` arms Chock for Claude Code only (`--agents claude`).

## Install
Claude Code (the other agents: see the table above):

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Needs: `git`, the GitHub CLI (`gh`) signed in, Python 3.9 or later and the repo's own toolchain. Chock is optional.
