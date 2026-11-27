# Comparison

How the engineering loop sits among other projects that take an idea to code with coding agents. This is a reading
of public documentation, not a test of any project. Every claim about another project links its source and was read
on 2026-11-26. Projects change; check the source before you rely on a row.

## How this was made

- A research job read the README and docs of 34 projects on 2026-11-26. GitHub search then found about ten close
  projects it had missed, and seven READMEs were read again as pages (cc-sdd, tenet, continuous-claude, metaswarm,
  Trellis, gsd-2 and google/elephant-goldfish-model). The superpowers, BMAD, gsd-core and qualitylayer pages could
  not be read that way, so rows about them rest on the research job's summary: less certain.
- Star counts come from the GitHub API on 2026-11-26. A project whose count was only an estimate is listed with no
  number.
- "Not documented in its README" means the README does not claim it. It does not mean the project lacks it.
- A guardrail counts as hard here only when a hook or the host refuses the action. An instruction or an optional
  check does not.
- The loop was read at plugin 0.12.6 on 2026-11-26 and the five properties below were rechecked against plugin
  0.12.7 for this page. Nothing in these projects was run.

## Widely used spec-driven projects

| Project | Stars (2026-11-26) | What its README describes | Enforcement, as we read it |
| --- | --- | --- | --- |
| [obra/superpowers](https://github.com/obra/superpowers) | 327k | Brainstorm, plan, test-driven development, debug and review | Instructions |
| [github/spec-kit](https://github.com/github/spec-kit) | 151k | Constitution, specify, clarify, plan, tasks, implement | Prompt gates; helper scripts can fail |
| [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) | 76k | Explore, propose, spec, design, tasks, apply, archive | Artifact checks |
| [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done) | 64k | Spec-driven work; archived, continued as [open-gsd/gsd-core](https://github.com/open-gsd/gsd-core) (12k) | Instructions |
| [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) | 56k | Analyst, product manager, architect, developer and QA roles | Role prompts |
| [mindfold-ai/Trellis](https://github.com/mindfold-ai/Trellis) | 15k | Plan, implement, check sub-agent, finish | Hooks inject context; some only warn |

These projects are far more widely used than the loop and cover spec writing for many agents. The loop is narrower:
it starts from a spec or backlog and drives it to a reviewed pull request.

## Closest in design

| Project | Stars (2026-11-26) | Its README describes | Not documented in its README |
| --- | --- | --- | --- |
| [Sennjen/claude-sdlc](https://github.com/Sennjen/claude-sdlc) | not recorded | Hook-enforced approval gates with an approvals file and audit log; a fresh-context design reviewer; parallel code and security reviewers; a pull request gated on reviews; SHA-256 fingerprints that make a verdict stale | A budget or a stop after repeated failures. It works one feature at a time, and its docs say the design-review hash gates nothing alone |
| [JeiKeiLim/tenet](https://github.com/JeiKeiLim/tenet) | 93 | Interview to spec to tasks; runs of 12 hours or more; three critics in fresh context; crash recovery and stall detection; a 120-minute job timeout | A branch, worktree or pull request flow. Retries are unlimited by default |
| [AnandChowdhary/continuous-claude](https://github.com/AnandChowdhary/continuous-claude) | 1.4k | A loop that opens pull requests, waits for checks and merges; a branch per iteration; `--max-cost`, `--max-duration`, `--stall-threshold` | A spec or backlog. It merges its own pull requests, one per iteration |
| [dsifry/metaswarm](https://github.com/dsifry/metaswarm) | 439 | Plan and design review gates, worktrees, pull request creation and a pull request shepherd; "never trusts subagent self-reports"; blocker-only re-runs capped at 10 rounds | Unattended backlog runs and approval hashing |
| [cluesmith/codev](https://github.com/cluesmith/codev) | 298 | Autonomous builders on an issue backlog in worktrees; architect and builders separated | Delivery is one pull request per issue |
| [gotalab/cc-sdd](https://github.com/gotalab/cc-sdd) | 3.8k | Approved specs to long autonomous implementation; a fresh implementer and reviewer | Branch or pull request automation |
| [OrchestratorInc/agent-orchestrator](https://github.com/OrchestratorInc/agent-orchestrator) | not recorded | Fleets of agents, a branch and worktree per task, CI to merge | Approval hashing and a one-pull-request mode |
| [marcusgoll/Spec-Flow](https://github.com/marcusgoll/Spec-Flow) | 97 | Idea to launch with quality gates and token budgets | Its gates are described as workflow steps |
| [frankbria/ralph-claude-code](https://github.com/frankbria/ralph-claude-code) | 9.7k | An autonomous loop with exit detection | Spec, review or pull request stages |

## What the loop documents

Five properties together. Each is in the code at the commit read, and the "Where" column says which file.

| Property | Where |
| --- | --- |
| Guardrails enforced by a hook that blocks | `loop_gate.py` as a hook in Claude Code, and optional git hooks |
| An approved plan locked by file hashes; the run refuses if it was edited | `check_backlog.py` (`approval.json`), checked before every item |
| One unattended run through an approved backlog on one project branch, ending in one pull request that a person merges | `project_run.py` |
| Critic and verifier agents that are not the author | The agent files under `skills/*/agents/` |
| Budgets and a stop after N failures in a row | The `Budget` and `Stop after` lines of `preflight.md`, enforced by the driver |

In the 44 projects surveyed we did not find one whose documentation describes all five together. That is a statement
about documentation on 2026-11-26. Several of the projects above document one or two of them well.

## Where the loop is behind

- It has not been tagged or released.
- It has never run on a real repository. The six live project dry runs used a built-in case in a sandbox
  ([Compatibility](compatibility.md)).
- The unattended driver is wired for Claude Code. The other ten agents are packaged and have never been installed.
- It cannot yet import specs written for Spec Kit, OpenSpec or BMAD. That is in review ([Roadmap](roadmap.md)).
- It does not give each item its own worktree. That is proposed, not approved.
- The gate is a guard against mistakes, not a boundary; its limits are listed in `gate-layers.md`.
