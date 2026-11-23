# Check packs: checks chosen by what the change touches

Read this in the plan, build and verify stages.

A check pack is a file of specific checks for one kind of change. There are seven, in `checks/` beside this file,
named after the area a change touches: **api**, **ui**, **data**, **security**, **infra**, **dependencies**,
**docs**. A pack is picked by what the task touches, from its plan and from its real diff; never by a role name,
and never all of them by default. A task that touches none of the areas gets none.

Each pack has five sections, and each agent applies its own:
| Section | Applied by |
| --- | --- |
| Plan | planner agent, plan challenger agent |
| Tests | test author agent, builder agent |
| Code | implementer agent, builder agent |
| Review | reviewer agent |
| Verify | verifier agent |

- **Select twice.** After the plan, `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" plan
  [spec-folder]/plan.md` prints the areas each task declares, the pack files and whether the security reviewer
  agent runs. On each task's diff, `... select_checks.py" diff --base [commit the task started from] --plan
  [spec-folder]/plan.md --task T[nn]` prints the areas the diff really touches, with the file or line that picked
  each one.
- **Hand over files.** Give each agent the pack files for its task, by full path, with its other inputs. An agent
  told only the area's name has not been given the pack.
- **An undeclared area is a finding.** When the diff selection exits 1 ("UNDECLARED by the plan"), the diff touches
  an area the plan did not declare. Read the line it printed: if it is real, the task escalates small → full, the
  agents get the added packs, and the plan's task gains the area; if the line is not what it looks like (a word in a
  comment, a test fixture), log why and carry on. It never passes unread.
- **The security reviewer agent** (`engineering-loop:security-reviewer-agent`) is the one check that gets its own
  session. It runs when a selection says "security reviewer agent: yes" (the security or dependencies area is
  touched), at the same time as the reviewer agent, and is given only the diff, the spec's requirements and
  constraints, the security pack, and the dependencies pack when a dependency changed. A blocking security finding
  is fixed like any other blocking finding, inside the fix rounds. You never waive one, downgrade it or decide it
  is acceptable; if it cannot be fixed within the task, the task is failed or goes to the user.
- The selection sees paths, lines added and lines removed, and the settings file's "Sensitive paths": any change to
  a file listed there, a deletion included, selects the security pack and the security reviewer agent. It prints why
  it picked each area. A pack that plainly applies and was not picked is yours to add.
