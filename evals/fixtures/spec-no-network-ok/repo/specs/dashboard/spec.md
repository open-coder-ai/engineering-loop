# Spec feature: Dashboard title

- Source: the user's request · Date: 2026-12-10
- Production repo: example/webapp · Branch: loop/dashboard-title

## Goal
Let a user rename the dashboard title, so several dashboards can be told apart.

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When `set_title` is called with a string of 1 to 40 characters, `get_title` returns it | unit |
| R2 | When `set_title` is called with an empty string or one over 40 characters, it raises `ValueError` and the title is unchanged | unit |
| R3 | Unchanged: with no title set, `get_title` returns "Dashboard" as it does today | unit |

## Not doing
- Any network call; the title is held in memory only.

## Size
quick · one setter and its tests
