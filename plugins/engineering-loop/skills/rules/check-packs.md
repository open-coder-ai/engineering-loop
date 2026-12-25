# Check packs: checks chosen by what the change touches

Read this in the plan, build and verify stages.

A check pack is a file of specific checks for one kind of change. There are eight, in `checks/` beside this file,
named after the area a change touches: **api**, **ui**, **data**, **security**, **infra**, **dependencies**,
**ai**, **docs**. A pack is picked by what the task touches, from its plan and from its real diff; never by a role name,
and never all of them by default. A task that touches none of the areas gets none.

Each pack has five sections, and each agent applies its own:
| Section | Applied by |
| --- | --- |
| Plan | planner agent, plan challenger agent |
| Tests | test author agent, builder agent |
| Code | implementer agent, builder agent |
| Review | reviewer agent, security reviewer agent, close security reviewer agent |
| Verify | verifier agent |

- **The plan picks the packs.** The plan reviewer agent compares each task's Checks line with
  the areas its sizing block and files select (`select_checks.py plan` does the same, on its own) and reports a
  mismatch, which refuses the plan. Build reads the packs the plan lists (build step 1 copies their paths into `.run/task-T[nn].md`) and never selects them;
  `select_checks.py plan [spec-folder]/plan.md --task T[nn] --section [section]` prints the section an agent is handed.
  On each task's diff, `python [plugin scripts path]/select_checks.py diff --base [commit the task started from] --plan
  [spec-folder]/plan.md --task T[nn]` prints the areas the diff really touches, with the file or line that picked
  each one: a check of the work against the plan.
- **Hand over the sections' file, not the pack.** Give each agent only the section it applies, with its other inputs: add
  `--section Plan|Tests|Code|Review|Verify --out [spec-folder]/.run/handoff/handed-[stage]-[agent].md` to
  `select_checks.py plan` or `diff` and name that file in the prompt, never paste it (`--only security,dependencies`
  limits it to those packs). The planner agent's file is written by
  `select_checks.py packs --section Plan --out [spec-folder]/.run/handoff/handed-plan-packs.md`: the Plan section of every pack, which is how it chooses the areas. An agent
  told only the area's name has not been given the pack; one handed the whole file has been given the other four
  sections it does not apply.
- **An undeclared area is a finding.** When the diff selection exits 1 ("UNDECLARED by the plan"), the diff touches
  an area the plan did not declare. Read the line it printed: if it is real, it is a PLAN GAP (the rules): the planner
  agent adds the area to the task's Checks line and sizing block, and build uses the packs of the amended plan. An
  UNDECLARED line is always a PLAN GAP back to plan, never logged and passed over (the rule is under Sizing in the
  rules skill).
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
- **The close security reviewer agent** (`engineering-loop:close-security-reviewer-agent`) always runs, whatever a selection
  says, on the whole change (base to head). It is given the Code and Review sections of the security pack, and of the
  dependencies pack when a dependency changed, and the spec's requirements and constraints. It does not replace the
  security reviewer agent, which keeps reviewing one task's diff.
- The selection sees paths, lines added and lines removed, and the settings file's "Sensitive paths": any change to
  a file listed there, a deletion included, selects the security pack and the security reviewer agent. It prints why
  it picked each area. A pack that plainly applies and was not picked is a PLAN GAP: the planner adds it to the task's Checks.
