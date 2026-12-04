# Comparison

How the engineering loop sits among other projects that take an idea to code with coding agents. This is a reading
of public documentation, not a test of any project. Every claim about another project links its source and was read
on 2026-11-26. Projects change; check the source before you rely on a row.

## How this was made

- A research job read the README and docs of 34 projects on 2026-11-26. GitHub search then found about ten close
  projects it had missed, and seven READMEs were read again as pages (cc-sdd, tenet, continuous-claude, metaswarm,
  Trellis, gsd-2 and google/elephant-goldfish-model). The superpowers, BMAD, gsd-core and qualitylayer pages could
  not be read that way, so rows about them rest on the research job's summary: less certain.
- No star counts are given: the figures we had could not be tied to a dated reading we can cite here.
- "Not documented in its README" means the README does not claim it. It does not mean the project lacks it.
- A guardrail counts as hard here only when a hook or the host refuses the action. An instruction or an optional
  check does not.
- The loop was read on 2026-11-26 and the five properties below were rechecked against `main` for this page.
  Nothing in these projects was run.

## Spec-driven projects

| Project | What its README describes (read 2026-11-26) | Enforcement, as we read it |
| --- | --- | --- |
| [obra/superpowers](https://github.com/obra/superpowers) | Brainstorm, plan, test-driven development, debug and review | Instructions |
| [github/spec-kit](https://github.com/github/spec-kit) | Constitution, specify, clarify, plan, tasks, implement | Prompt gates; helper scripts can fail |
| [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) | Explore, propose, spec, design, tasks, apply, archive | Artifact checks |
| [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) | Spec-driven work; archived, continued as [open-gsd/gsd-core](https://github.com/open-gsd/gsd-core) | Instructions |
| [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) | Analyst, product manager, architect, developer and QA roles | Role prompts |
| [mindfold-ai/Trellis](https://github.com/mindfold-ai/Trellis) | Plan, implement, check sub-agent, finish | Hooks inject context; some only warn |

Several of these projects cover spec writing for many agents. The loop is narrower:
it starts from a spec or backlog and drives it to a reviewed pull request.

## Closest in design

| Project | Its README describes (read 2026-11-26) | Not documented in its README (read 2026-11-26) |
| --- | --- | --- |
| [Sennjen/claude-sdlc](https://github.com/Sennjen/claude-sdlc) | Hook-enforced approval gates with an approvals file and audit log; a fresh-context design reviewer; parallel code and security reviewers; a pull request gated on reviews; SHA-256 fingerprints that make a verdict stale; its docs say the design-review hash gates nothing alone | A budget, a stop after repeated failures, or work on more than one feature at a time |
| [JeiKeiLim/tenet](https://github.com/JeiKeiLim/tenet) | Interview to spec to tasks; runs of 12 hours or more; three critics in fresh context; crash recovery and stall detection; a 120-minute job timeout | A branch, worktree or pull request flow; a limit on retries |
| [AnandChowdhary/continuous-claude](https://github.com/AnandChowdhary/continuous-claude) | A loop that opens pull requests, waits for checks and merges them; a branch per iteration; `--max-cost`, `--max-duration`, `--stall-threshold`; an example prompt that reads `SPEC.md` and splits the work; a `--worktree` option | Approval by file hash; a single pull request for a whole backlog that a person merges |
| [dsifry/metaswarm](https://github.com/dsifry/metaswarm) | Plan and design review gates, worktrees, pull request creation and a pull request shepherd; "never trusts subagent self-reports"; blocker-only re-runs capped at 10 rounds | Unattended backlog runs; approval hashing |
| [cluesmith/codev](https://github.com/cluesmith/codev) | Autonomous builders on an issue backlog in worktrees; architect and builders separated | Approval by file hash; a single pull request for a whole backlog |
| [gotalab/cc-sdd](https://github.com/gotalab/cc-sdd) | Approved specs to long autonomous implementation; a fresh implementer and reviewer | Branch or pull request automation |
| [OrchestratorInc/agent-orchestrator](https://github.com/OrchestratorInc/agent-orchestrator) | Fleets of agents, a branch and worktree per task, CI to merge | Approval hashing; a one-pull-request mode |
| [marcusgoll/Spec-Flow](https://github.com/marcusgoll/Spec-Flow) | Idea to launch with quality gates and token budgets | Gates that a hook enforces |
| [frankbria/ralph-claude-code](https://github.com/frankbria/ralph-claude-code) | An autonomous loop with exit detection | Spec, review or pull request stages |

## What the loop documents

Five properties together. Each is in the code at the commit read, and the "Where" column says which file.

| Property | Where |
| --- | --- |
| Guardrails enforced by a hook that blocks | `loop_gate.py` as a hook in Claude Code, and optional git hooks |
| An approved plan locked by file hashes; the run refuses if it was edited | `check_backlog.py` (`approval.json`), checked before every item |
| One unattended run through an approved backlog on one project branch, ending in one pull request that a person merges | `project_run.py` |
| Critic and verifier agents that are not the author | The agent files under `skills/*/agents/` |
| Budgets and a stop after N failures in a row | The `Budget` and `Stop after` lines of `preflight.md`, enforced by the project steps |

In the 44 projects surveyed we did not find one whose documentation describes all five together. That is a statement
about documentation on 2026-11-26. Several of the projects above document one or two of them well.

## Where the loop is behind

- It has no release; one baseline tag, `driver-baseline-2026-12-04`, exists.
- It has never run on a real repository. The six live project dry runs used a built-in case in a sandbox
  ([Live project dry runs](dry-runs.md)).
- The lead agent and the run step are wired for Claude Code. The other ten agents are packaged and have never been installed.
- Its importer for specs written for Spec Kit, OpenSpec or BMAD is experimental ([Mapping](mapping.md)).
- It does not give each item its own worktree, which some of the projects above document.
- The gate is a guard against mistakes, not a boundary; its limits are listed in `gate-layers.md`.
