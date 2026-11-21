# Open Coder Engineering Loop

A Claude Code plugin for personal projects: one command takes an idea or a GitHub issue to a merged pull request.

    /engineering-loop:run add rate limiting to the public API
    /engineering-loop:run #42 --pr-only

**spec → plan → build → verify → ship**, run by an orchestrator agent (your main session) that starts independent
sub-agents, each in its own fresh session, so no session checks its own work.

| Stage | Command | Agents the orchestrator agent starts | Output |
| --- | --- | --- | --- |
| Setup (once per repo) | `/engineering-loop:setup` | none | `.engineering-loop.md`, guardrails armed |
| Spec | `/engineering-loop:spec` | spec critic agent | `specs/[nnn]-[slug]/spec.md` |
| Plan | `/engineering-loop:plan` | explorer agent, planner agent, plan challenger agent | `plan.md` |
| Build | `/engineering-loop:build` | small task: builder agent, reviewer agent. Full task: test author agent, implementer agent, reviewer agent | one commit per task |
| Verify | `/engineering-loop:verify` | verifier agent | `verify.md` |
| Ship | `/engineering-loop:ship` | implementer agent (CI fixes) | pull request, merged when green |
| Retro | `/engineering-loop:retro` | none | findings per agent across recent runs |

## Layout
Each stage is one skill folder holding its own inner loop: the stage's instructions for the orchestrator agent, and
the agents that stage starts.

```
skills/
  run/      SKILL.md                      the outer loop: runs the stages in order
  rules/    SKILL.md  templates/          rules and file templates shared by every stage
  setup/    SKILL.md
  spec/     SKILL.md  agents/ spec-critic-agent.md
  plan/     SKILL.md  agents/ explorer-agent.md  planner-agent.md  plan-challenger-agent.md
  build/    SKILL.md  agents/ test-author-agent.md  implementer-agent.md  builder-agent.md  reviewer-agent.md
  verify/   SKILL.md  agents/ verifier-agent.md
  ship/     SKILL.md                      borrows the implementer agent from build
  retro/    SKILL.md
```
`plugin.json` lists the agent files so Claude Code registers them as sub-agents.

## Guardrails: Chock, one tool inside the loop
The loop is the lifecycle; its own rules are instructions to agents. [Chock](https://github.com/open-coder-ai/chock)
plugs in as the enforcement: deterministic checks in the agent's hook, at commit and in CI.
`/engineering-loop:setup` arms whatever Chock policies are committed in the repo and tells you what is missing. Only
a person changes what Chock enforces, so adding policies to a repo is one command in your own terminal, once
(`python guardrails/setup_guardrails.py` from this repo). A project created from a template that already has Chock
committed needs no manual step at all. See `docs/chock-integration.md`.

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
The first run writes `.engineering-loop.md` at the repo root from what it finds (test commands, default branch, CI).
Set `Merge policy: pr-only` there, or pass `--pr-only`, to stop at an open pull request.
Pass `--no-questions` to never be asked anything; assumptions are listed at the top of the spec.

## Hard stops
The loop never pushes to the default branch directly, force-pushes, deletes data, touches secrets, weakens tests,
disables CI checks, bypasses a guardrail tool such as Chock, or publishes, releases or deploys unless
`.engineering-loop.md` allows it.

## Install
    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Needs: `git`, the GitHub CLI (`gh`) signed in, the repo's own toolchain, and `chock` for guardrails.
