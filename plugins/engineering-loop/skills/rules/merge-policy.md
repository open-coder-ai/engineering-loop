# Merge policy

The loop stops at an open, verified pull request unless all three hold, in which case it may merge:
1. the settings file says "Merge policy: auto" (new settings files say pr-only);
2. GitHub enforces required status checks on the production repo's default branch;
3. the gate has recorded a hook call for this production repo in the last 12 hours (the hook writes a marker in the
   person's own folder, outside both repos). Never write, copy or edit that marker.

`python "${CLAUDE_SKILL_DIR}/../../scripts/merge_policy.py"` decides and prints one line, "merge policy: auto" or
"merge policy: pr-only" with the reason. Never decide it yourself, and never work towards making it say auto: do
not edit the settings file's merge policy, branch protection or the hook file. A requirement that is "cannot tell"
is a pull request for a person, never a merge by the loop.

A spec folder with an `item.json` is an item of a project: read `project-mode.md`: for an item the merge
policy is read from the approved project folder, never from the settings file.
