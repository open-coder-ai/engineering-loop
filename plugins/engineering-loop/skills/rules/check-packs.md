# Check packs: checks chosen by what the change touches

Read this in the plan, build and verify stages.

A check pack is a file of specific checks for one kind of change. There are eight, in `checks/` beside this file,
named after the area a change touches: **api**, **ui**, **data**, **security**, **infra**, **dependencies**,
**ai**, **docs**. A pack is picked by what the task touches, from its plan and from its real diff; never by a role name,
and never all of them by default. A task that touches none of the areas gets none.

Each pack has five sections, and each agent applies its own:
| Section | Applied by |
| --- | --- |
| Plan | planner agent, plan reviewer agent, plan challenger agent |
| Tests | test author agent, builder agent |
| Code | implementer agent, builder agent |
| Review | reviewer agent, security reviewer agent |
| Verify | verifier agent |

- **The plan picks the packs.** The plan reviewer agent (plan step 4) reads the Plan section of each pack and lists in
  `tasks[].checks` of `[spec-folder]/.run/plan-review.json` every area a task's declared files, sizing flags or the
  settings file's Sensitive paths select; `check_coverage.py [spec-folder] --stage plan --review` checks that each name
  is a real pack. Build reads the packs the plan review lists for the task (build step 1 copies their paths into
  `.run/task-T[nn].md`) and never selects them. On each task's diff, `... select_checks.py" diff --base [commit the task
  started from]` prints the areas the diff really touches, with the file or line that picked each one: a check of the
  work against the plan. An area it prints that `plan-review.json` does not list for the task is a PLAN GAP.
- **Hand over the section, not the file.** Give each agent the path of each pack it applies and the name of the one
  section it reads (Plan, Tests, Code, Review or Verify), and tell it to read only that section. The planner agent is
  given the Plan section of every pack, which is how it chooses the areas. An agent told only the area's name has not
  been given the pack; one told to read the whole file has been given the other four sections it does not apply.
- **An undeclared area is a finding.** When the diff selection prints an area the plan review does not list for the task,
  the diff touches an area the plan did not declare. Read the line it printed: if it is real, it is a PLAN GAP (the
  rules): the planner agent adds the area to the task's Checks line and sizing block, the plan review runs again, and
  build uses the packs of the amended plan. It is always a PLAN GAP back to plan, never logged and passed over (the
  rule is under Sizing in the rules skill).
- **The security reviewer agent** (`engineering-loop:security-reviewer-agent`) is the one check that gets its own
  session. It runs when a selection says "security reviewer agent: yes" (the security or dependencies area is
  touched), at the same time as the reviewer agent, and is given only the diff, the spec's requirements and
  constraints, the Code and Review sections of the security pack, and of the dependencies pack when a dependency changed. A blocking security finding
  is fixed like any other blocking finding, inside the fix rounds. You never waive one, downgrade it or decide it
  is acceptable; if it cannot be fixed within the task, the task is failed or goes to the user.
- **What the `ai` selection leaves out.** It picks a model client's import or call, a provider's API URL path, and
  prompt or evaluation files; it does not pick `.messages.create(` or `.completions.create(` alone (an SMS client
  uses the same name), `.converse(` alone, or a dependency manifest line (the dependencies pack covers a new SDK).
  A task that needs the pack anyway names `ai` on its `Checks:` line, which selects it.
- The selection sees paths, lines added and lines removed, and the settings file's "Sensitive paths": any change to
  a file listed there, a deletion included, selects the security pack and the security reviewer agent. It prints why
  it picked each area. A pack that plainly applies and was not picked is a PLAN GAP: the planner adds it to the task's Checks.
