# Merge policy

Only a person merges into the default branch, so a loop run ends at an open, verified pull request. Standalone, the
loop runs `loop_gate.py check pr` and leaves the pull request for a person; it never merges it.

A spec folder with an `item.json` is an item of a project: read `project-mode.md`. An item run opens no pull request
and merges nothing: it pushes its own `loop/` branch, and the project driver delivers it to the project branch. The
final pull request to the default branch is opened and merged by a person; `project_run.py finish` writes the final
record, and the project-lead skill's finish report names the command.

No script prints a merge policy. The answer is always "merge policy: pr-only (only a person merges into the default
branch)": the ship step records that line in progress.md's Merge policy field, and the project driver, never an
agent, delivers an item into its project branch. Never decide it yourself, and never work towards making
it say auto: do not edit the settings file's merge policy, branch protection or the hook file. A requirement that is
"cannot tell" is a pull request for a person.
