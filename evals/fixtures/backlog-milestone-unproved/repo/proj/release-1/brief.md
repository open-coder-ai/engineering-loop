# Brief: notes

- Source: an idea · Date: 2026-12-01
- Production repo: acme/notes · Project branch: project/release-1
- Phase: single

## Goal
A small command line tool to add notes and find them again.

## Users
| Who | What they do with it |
| --- | --- |
| A person | adds and finds notes |

## Goals
| ID | Goal | Milestone |
| --- | --- | --- |
| G1 | A person can add and find notes | M1 |
| G2 | Search answers in under 300 ms at the 95th percentile | M2 |

## Not doing
- A web screen

## Milestones
| ID | Name | What it proves | After |
| --- | --- | --- | --- |
| M1 | Core | a person can add and find a note end to end | none |
| M2 | Fast search | a search over ten thousand notes stays under the target | M1 |
