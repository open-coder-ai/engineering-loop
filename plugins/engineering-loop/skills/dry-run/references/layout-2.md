# On layout 2 (`start --layout 2`, and always for `feature-overlap` and `project-guarded`)

The project folder holds a `.layout` marker, and `report` reads it: the checks are the same with the layout-2 names. A
one-spec case files its feature under the `single` split (`loop/<feature>` for its branch, `feature folder` for its
folder: `loop_features.py add --name [feature] --split single` makes it). A project case has one folder per split
(`[project]/[split]`, branch `project/[split]`) with one folder per feature; `start` approves each split and all its
features (sandbox only, said as above). The lead runs `project_step.py start --split [split]`, `run --feature [feature]`,
`tip` and `finish` for each split; `dry_run.py lead --dry` prints the lead session's exact command and its caps (the
`--usd` budget, the `--hours` limit, the permission mode) and starts no session. The `report` lines are those of a
split, each with the feature's name for the item's, and begin with the split's name when the project has more than one
split. Every sandbox has its own loop home, `<sandbox>/loop-home`, which `start` prints: the feature checkouts
(`<loop home>/work/<project>/`), the driver files, the gate's records and the hook logs are in it, and the lead and item
sessions run with it as `ENGINEERING_LOOP_HOME`. Your own loop home holds only the record that proves `start` made the
sandbox (`clean` trusts only that, and the gate of a session you drive by hand takes the sandbox's specs repo from it) and the pointer to the last sandbox started. Run a loop script yourself in the
sandbox with `dry_run.py exec` (step 2 of `SKILL.md`): it sets the sandbox's loop home for that script, and you never set
`ENGINEERING_LOOP_HOME`. `dry_run.py clean` removes the sandbox with its
loop home. For `feature-overlap`
`report` prints the `NOTE` lines of what the lead's skill says to do about the overlap (quoting the skill's lines);
they are for a live run and change no verdict.
