# Folder mode

Read only when a stage's Folder mode line finds the project in folder mode (no git). One section per stage: read the
one for the stage you are in, and the stage's own text for everything it does not change here.

**Snapshot.** Run `python [plugin scripts path]/folder_backend.py --state [state folder] snapshot [project folder]`,
the state folder being the one `loop_paths.py set --folder [project folder]` printed. It is a person's step: run it with your Bash
tool, written out with no `$` in it, and the person's Allow at the app's permission prompt is the command's snapshot (the loop's own snapshots, at a lock and at delivery, are the loop's and take no prompt; `SECURITY.md`,
"A person's step from inside the agent app"). The head it prints is the anchor: the person keeps it where the agent cannot write.

## spec
In folder mode there is no commit: where this stage says commit, take a snapshot of the project folder (Snapshot, above) and have the person keep the head it prints. The scripts below read an issue, not the folder, so they run the same in both modes.

## plan
In folder mode there is no commit: where this stage says commit, take a snapshot of the project folder (Snapshot, above) and have the person keep the head it prints. `select_checks.py packs` and `plan`, and `check_coverage.py --seal` and `--stage plan`, read the plan and spec folders only, so they run as written. Never run `check_coverage.py --stage verify` here: in folder mode it refuses.

## build
Folder mode has no commit and no branch: a snapshot (Snapshot, above) stands for a commit, its number is the `[base]` a task started from, and "the loop branch's head" is the latest snapshot. Take one before a task's first agent. Every script that prints a head hash, a lock included, makes the person keep that hash as the anchor; every `[hash]` below is the one they kept. The spec folder must be inside the project folder, or `lock` refuses. In step 3 neither the small path's commit nor `lock --commit` exists: on both paths run `python [plugin scripts path]/check_tests_locked.py record --folder [project folder] --manifest [spec-folder]/.run/handoff/T[nn]/handover.json [test files]` (name the files: there is no HEAD to say which changed), then `python [plugin scripts path]/check_tests_locked.py lock [spec-folder] --task T[nn] --folder [project folder] --manifest [spec-folder]/.run/handoff/T[nn]/handover.json`, with `--also`, `--reason`, `--approved-by` and `--drop` as in git mode, and the same two calls for a correction. Step 5a (guard scan) is skipped with the line "guard scan skipped: folder mode has no git diff". Where the text reads `git diff [base]` or `git status`, run the command of Snapshot (above) yourself with `diff [base snapshot] [latest snapshot]` in place of `snapshot [project folder]` (`changed` in place of `diff` lists the files; only `snapshot` is a person's step) and write what it prints to a file in the spec folder with the Write tool, for the agents to read; `loop_gate.py check commit` becomes `python [plugin scripts path]/loop_gate.py check snapshot --folder [project folder] --anchor [hash]`. `loop_git.py` and `git` are never run.

## verify
The candidate is the latest snapshot, not a commit: take one (Snapshot, above) and have the person keep the head hash it prints; every `[hash]` below is that. Step 1 has no branch to bring up to date: skip it. Step 2 is `verify_checkout.py prepare --folder [project folder] --anchor [hash]` (it prints `checkout:` and `snapshot:`), step 3 is `verify_record.py stamp-folder [spec-folder] --folder [project folder] --anchor [hash]`, and step 5's record check is `verify_record.py check-folder [spec-folder] --folder [project folder] --anchor [hash]`; `seal`, `status` and `clean` run as written. `select_checks.py diff` takes `--repo [project folder] --base [snapshot number]`. The verifier agent and the reviewer agent read changes from a file you write into the spec folder from what `folder_backend.py diff` or `changed` prints for two snapshots (the build section says how), never through `loop_git.py` or `git`. Step 5b (guard scan) is skipped with the line "guard scan skipped: folder mode has no git diff".
