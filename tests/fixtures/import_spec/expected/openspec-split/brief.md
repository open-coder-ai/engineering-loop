# Brief: Add quiet hours

- Source: OpenSpec change folder add-quiet-hours · Date: 2026-12-09
- Production repo: [to fill in] · Project branch: project/openspec-split
- Phase: single

## Goal
People get alerts at night. They want to choose hours in which alerts wait until morning.

## Users
| Who | What they do with it |
| --- | --- |
| to fill in | to fill in |

## Goals
<!-- Imported, one per story or requirement. An ID is G and digits only. -->
| ID | Goal | Milestone |
| --- | --- | --- |
| G1 | notifications: Quiet hours setting - The system SHALL let a person choose a start and an end time for quiet hours. | M1 |
| G2 | notifications: Hold alerts - The system MUST hold an alert while the person's quiet hours are on. | M1 |

## Not doing
- Different hours for different alert types
- Quiet hours for a whole team

## Milestones
| ID | Name | What it proves | After |
| --- | --- | --- | --- |
| M1 | Add quiet hours | the imported scope works | none |

## Imported requirements and criteria
<!-- Not traced to an item: put each one in the Must line of the item that proves it, then delete it here. -->
- Approach: Store a start and an end time for each person and check them when an alert is about to be sent.


## Open questions
<!-- Every gap the importer found. Answer each one, then delete the line. Nothing here is approved. -->
- specs/notifications: requirement 'Always send at once' is removed; no item is written for a removal, add one
- rules.md: no standing rule was imported; add the rules every item must honour, or leave it empty
- preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers; fill them in
- brief.md: the requirements under 'Imported requirements and criteria' are traced to no item; put each in the Must line of the item that proves it
- each item became a feature folder named from its title (settings, alert-sender); rename any folder you want named otherwise before the first commit: the name is the id the loop runs by
