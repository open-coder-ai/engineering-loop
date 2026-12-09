# Brief: Plant care reminders

- Source: BMAD PRD prd-plant-care.md and architecture file arch-spine.md · Date: 2026-12-09
- Production repo: [to fill in] · Project branch: project/plant-care-reminders
- Phase: single

## Goal
People forget to water houseplants and lose them. A reminder at the right day would keep them alive.

## Users
| Who | What they do with it |
| --- | --- |
| Plant owner | adds plants and gets a reminder when one needs water |
| Household member | marks a plant as watered for the others |

## Goals
<!-- Imported, one per story or requirement. An ID is G and digits only. -->
| ID | Goal | Milestone |
| --- | --- | --- |
| G1 | OKR-1: a plant owner sets up a first plant in under two minutes | M1 |
| G2 | OKR-2: reminders arrive on the day a plant needs water [ASSUMPTION: a daily check is enough] | M1 |

## Not doing
- Plant disease identification
- A shop for plants

## Milestones
| ID | Name | What it proves | After |
| --- | --- | --- | --- |
| M1 | Plant care reminders | the imported scope works | none |


## Open questions
<!-- Every gap the importer found. Answer each one, then delete the line. Nothing here is approved. -->
- prd: assumption to confirm: OKR-2: reminders arrive on the day a plant needs water
- prd: open question: Which channel carries a reminder, push or email (OQ-1)
- prd: deferred: Which channel carries a reminder, push or email (OQ-1)
- backlog.md: each item's size is its number of Must lines, not an estimate; set it
- rules.md: each imported rule names no enforcement yet; give each one (test, guardrail, sensitive path, check pack or gate)
- preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers; fill them in
