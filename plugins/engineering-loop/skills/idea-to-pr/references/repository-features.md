# Intake step 7: repository, then features

7. **Repository, then features.** Before the feature files, so the split is approved once: write `preflight.md`'s
   repository lines (production repo and default branch, install and test commands, CI) and run
   `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" repo [specs repo]/[project]/[split]` from the production repo. It runs only
   preflight's repository checks (origin has the default branch, read from origin itself; the specs repo has a
   remote; the test commands pass on origin's default branch; check 5 prints what GitHub says about required status
   checks on the default branch, and that line is a fact, not a verdict) and needs no approval. Then read
   `.github/workflows` yourself and tell the person which workflow runs on a new or updated pull request into the
   default branch. One does not when its `on:` lacks `pull_request`, its `branches` or `branches-ignore` leave the
   default branch out, or its `types` omit opened, synchronize and reopened; a `paths` filter may skip it; a shape
   you cannot read is unknown, not a pass. If none runs, say so: the final pull request needs a CI run.
   A new repository gets its bootstrap here, before the split into features (step 7's new-repository file).
   A `fail` of check 3 because the specs repo has no remote: ask the person for the address of the empty repository they made for the specs (https or ssh), then run
   `python [plugin scripts path]/specs_remote.py add [specs repo] [address]` as its own Bash call. It is a person's step: the app shows the person the address and the specs repo, and it runs only on their Allow; if they deny it or the call is refused, stop and say there is no remote. It is the only way the specs repo gets a remote: the gate refuses `git remote add` there, and you never work around it, with `gh repo create --push` or anything else. Run `repo` again until every line passes, and report a `fail` that only the person can settle. Then split, size and
   order the work into features on top of what is there. Propose each feature name from its goal; the person confirms
   or edits each name. Reserve each with
   `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_features.py" add --name [feature] --split [split]`, then read the `feature.md` it created (a Write to an unread file fails) and fill it
   from `templates/feature.md` (one file per feature; it replaces layout 1's `backlog.md`): Goal, Must, Not doing, After, Areas, Size, Screens and the references it
   needs. Each milestone of the brief ends with an end-to-end feature: it runs the whole system, by the preflight's
   `End-to-end tests:` command, over what the milestone says it proves, and comes after every other feature of that
   milestone. Never choose a suffix or number for a taken name, never rename one, and never use another split's
   feature in
   `After`. For a repo that has code, start `engineering-loop:explorer-agent` first (as the
   plan skill does) and write the feature files from what exists.
