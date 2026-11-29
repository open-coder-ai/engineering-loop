# Project verify: [project]

<!-- The next two lines are checked, not read: `project_run.py finish` writes them, or print them with `project_verify.py stamp [project folder]`.
     This file is [project folder]/project-verify.md, beside the project/ folder, so the approval hash never sees it.
     `project_verify.py check` vouches for: the head, the approval hash, the lock hash, the item table against the approved backlog and status.json, the merged commits on the branch, and the human-check table against the approved human-checks.md. The Commands, goal and rule rows are self-reported: a person reads them before merging. Any [bracketed] placeholder or driver stub left in a row refuses the record. -->
- Commit verified: [full 40-character hash of the project branch head] · Approval: sha256 [hash of approval.json] · Project lock: sha256 [hash of tests-lock.json, or none]
- Items: [n] · Merged: [n] · Failed: [n] · Parked: [n] · Blocked: [n]

## Commands run (real output)
| Command | Result | Notes |
| --- | --- | --- |
| [a command of preflight.md's suite, as written there] | pass | [the runner's own summary line] |

## Every goal
| ID | Goal | Items | Result | Reason |
| --- | --- | --- | --- | --- |
| [G1] | [the goal] | [W001, W002] | [pass, fail or cannot tell] | [required unless pass] |

## Every rule
| ID | Rule | Rule test (file) | Ran and passed | Result |
| --- | --- | --- | --- | --- |
| [P1] | [the rule] | [tests/invariants/test_x.py] | [the runner's own summary line] | [pass, fail or cannot tell] |

## Every item
<!-- One row per item in status.json, repair items included, copied from it: State, the commit and the reason as the driver wrote them. -->
| ID | State | Commit verified | Reason |
| --- | --- | --- | --- |
| [W001] | [merged] | [full 40-character hash] | |

## Human checks still to do
<!-- One row per check in the approved human-checks.md, its ID, check and items copied from it; a missing, repeated, changed or added row refuses the record. -->
| ID | Check | Items |
| --- | --- | --- |
| [H1] | [the check] | [W001] |

## Scope
- Built but in no item: [list or "none"] · In "Not doing" but built: [list or "none"]
