# Spec [feature]: [title]

Read: [each repo file you opened in step 1 of the spec skill, or "none"]

- Source: [the user's request, or issue #n] · Date: [date]
- Production repo: [owner/name] · Branch: loop/[feature]

## Assumed (only when something was decided instead of asked)
| # | What was assumed | Why |
| --- | --- | --- |

## Goal
[Two or three sentences: what changes for the user of this project, and why.]

## Requirements
<!-- Each: a trigger, a behaviour, and a number or clear pass/fail. One behaviour each. No design. -->
<!-- Behaviour that must stay as it is: start the requirement with "Unchanged:"; it gets a pin test. -->
<!-- An ID is R and digits only: R1, R2, ... Never R7a, R-7, R7.1 or REQ-7; renumber instead. -->
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When …, the system … within … | |
| R2 | Unchanged: …, as it does today | |

## Questions for the plan (only when the request seems to need more than it asks)
- [A question, never a requirement]

## Request budget (only if the spec adds network requests per page or flow; otherwise leave this section out)
- [Per page or flow: how many requests, at most, and what each is for]

## Not doing
- [What is deliberately out of scope]

## Constraints
- [Things that must stay as they are: public API, data format, supported versions, performance]

## Size
[small | normal | large] · [n] tasks · [one line on why]
<!-- n is the expected task count, a number or a range (5-6). The class comes from the counts: small is up to 3
     requirements and 1 task, normal up to 20 requirements and 8 tasks, large more. `check_coverage.py --stage spec` refuses a line that
     disagrees with the requirement table, and after the plan, with the plan's task count. -->
