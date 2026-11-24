# Merge policy

Only a person merges into the default branch, so a loop run ends at an open, verified pull request. Standalone, the
loop runs `loop_gate.py check pr` and leaves the pull request for a person; it never merges it.

A spec folder with an `item.json` is an item of a project: read `project-mode.md`. An item run opens no pull request
and merges nothing: it pushes its own `loop/` branch, and the project driver delivers it to the project branch. The
final pull request to the default branch is opened and merged by a person; `project_run.py finish` prints its
command.

`python "${CLAUDE_SKILL_DIR}/../../scripts/merge_policy.py"` prints one line, "merge policy: auto" or
"merge policy: pr-only" with the reason. It records nothing itself: the ship step records the line with
`collect_run_summary.py progress --merge-policy [line]`. "auto" is only ever the answer for an item into its project
branch, and it still means the driver merges, never an agent. Never decide it yourself, and never work towards making
it say auto: do not edit the settings file's merge policy, branch protection or the hook file. A requirement that is
"cannot tell" is a pull request for a person.
