# Coming from another framework

Where a command of another spec-driven framework sits in the engineering loop. Each row names the closest
equivalent, never the same thing: the loop's stages differ in what they check and who runs them. Command names were
read from each project's own README (and, for BMAD, its planning page) on 2026-11-27; they change, so check the source
before you rely on a row. Nothing in these projects was run.

The loop's front door for a whole project is `/engineering-loop:idea-to-pr`; one feature without it is
`/engineering-loop:run`. See [Getting started](getting-started.md) for both.

## Spec Kit

Read on 2026-11-27 from [github/spec-kit](https://github.com/github/spec-kit) (README, minimal flow).

| Spec Kit | Closest equivalent here | Differs in |
| --- | --- | --- |
| `/speckit-constitution` | `rules.md`, written at intake by `/engineering-loop:idea-to-pr` | Each rule names how it is enforced; the backlog challenger agent reports one that does not |
| `/speckit-specify` | `/engineering-loop:spec` for one feature; `brief.md` at intake for a whole project | The spec goes to an independent critic agent before the plan |
| `/speckit-plan` | `/engineering-loop:plan`; `decisions.md` at intake for the stack | An independent plan challenger agent attacks it |
| `/speckit-tasks` | The tasks in `plan.md`; at intake for a project, one `feature.md` per feature (layout 1: `backlog.md`) | Tests are written before the code and locked |
| `/speckit-implement` | `/engineering-loop:build` | Independent test author, implementer and reviewer agents; the gate runs before each commit |
| `/speckit-converge` | `/engineering-loop:verify` | A fresh verifier agent checks each requirement against the exact commit |

## OpenSpec

Read on 2026-11-27 from [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) (README).

| OpenSpec | Closest equivalent here | Differs in |
| --- | --- | --- |
| `/openspec-explore` | The conversation in `/engineering-loop:idea-to-pr` (idea, feasibility tests, design) | Intake ends in a folder you approve |
| `/openspec-propose` | `/engineering-loop:spec`, then `/engineering-loop:plan` | A spec and a plan, each with its own independent critic |
| `/openspec-apply-change` | `/engineering-loop:build` | Tests first, a review per task |
| `/openspec-archive-change` | `/engineering-loop:ship`, after `/engineering-loop:verify` | No archive step: the loop ends at an open pull request, and the spec folder stays in the specs repo |

## BMAD

Read on 2026-11-27 from [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) (README and
`docs/plan/choose-a-planning-path.md` on `main`, which the README calls a V7 preview alpha; its names may change).

| BMAD | Closest equivalent here | Differs in |
| --- | --- | --- |
| `bmad-agent-analyst` (a brief) | `brief.md`, step 1 of `/engineering-loop:idea-to-pr` | You answer in your own session; no persona |
| `bmad-agent-pm` (a PRD) | `brief.md` and the feature files (layout 1: `backlog.md`) from `/engineering-loop:idea-to-pr` | The work is split into features sized to one run |
| `bmad-ux` | `design.md` and its mocks, step 3 of `/engineering-loop:idea-to-pr`, when the product has screens | Mocks are static files you open and accept |
| `bmad-architecture` | `decisions.md` (Stack and Runs on), step 4 of `/engineering-loop:idea-to-pr` | Every choice carries its reason and rejected options |
| `bmad-agent-po` (requirements and tickets) | The feature files with the backlog challenger agent, and `check_backlog.py` | One approval of the split's documents, then of each feature, by file hashes |
| `bmad-build` | `/engineering-loop:run` for one change | The run ends at a verified pull request that a person merges |

## Your existing documents

The experimental `import-spec` skill reads a Spec Kit feature folder, an OpenSpec change folder or a BMAD PRD and
drafts the intake folder from it. Its mappings follow each tool's documented layout as read on 2026-11-26.
The draft is only your input: you review it, answer its open questions and approve it as for any intake.
