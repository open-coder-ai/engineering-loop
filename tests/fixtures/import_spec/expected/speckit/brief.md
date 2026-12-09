# Brief: Shared shopping list

- Source: Spec Kit feature folder 001-shared-list · Date: 2026-12-09
- Production repo: [to fill in] · Project branch: project/shared-shopping-list
- Phase: single

## Goal
Two people keep one shopping list and see each other's changes.

## Users
| Who | What they do with it |
| --- | --- |
| to fill in | to fill in |

## Goals
<!-- Imported, one per story or requirement. An ID is G and digits only. -->
| ID | Goal | Milestone |
| --- | --- | --- |
| G1 | Keep one list: A person adds and removes items on a list they own. (P1) | M1 |
| G2 | Share the list: The owner invites one other person, who then sees the same items. (P2) | M1 |

## Not doing
- Phone apps are out of scope for the first version.

## Milestones
| ID | Name | What it proves | After |
| --- | --- | --- | --- |
| M1 | Shared shopping list | the imported scope works | none |

## Imported requirements and criteria
<!-- Not traced to an item: put each one in the Must line of the item that proves it, then delete it here. -->
- FR-001: System MUST let a person add and remove items.
- FR-002: System MUST let the owner share a list with one other person.
- FR-003: System MUST sign people in by [NEEDS CLARIFICATION: sign-in method not stated - email link, password?]
- SC-001: A person adds an item in under five seconds.
- Edge case: What happens when two people remove the same item at once?


## Open questions
<!-- Every gap the importer found. Answer each one, then delete the line. Nothing here is approved. -->
- spec.md: sign-in method not stated - email link, password?
- plan.md: Performance Goals is not set; decide it and record it in decisions.md
- plan.md: Scale/Scope is not set; decide it and record it in decisions.md
- W001 names G1 only because nothing in the source ties it to a goal; confirm or change
- W002 names G1 only because nothing in the source ties it to a goal; confirm or change
- rules.md: no standing rule was imported; add the rules every item must honour, or leave it empty
- preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers; fill them in
- brief.md: the requirements under 'Imported requirements and criteria' are traced to no item; put each in the Must line of the item that proves it
