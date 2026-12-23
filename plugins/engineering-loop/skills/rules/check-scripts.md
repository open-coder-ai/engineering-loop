# Check scripts

Python scripts (standard library only) in `scripts/` at the plugin root, two folders above each stage's
`SKILL.md`, do the work that is exact: `loop_paths.py` says where the specs go, `loop_features.py` reserves a
feature name, `select_checks.py` picks the check packs for a task, and
`check_coverage.py`, `check_sizing.py`, `check_tests_locked.py`, `verify_record.py`, `collect_run_summary.py` and
`loop_gate.py` do the checks. Each stage names the one to run and when; `--help` lists the arguments. The path and
the exit codes are in `SKILL.md`, "Read at the step".
- **Folders.** Run every command for the production repo from the production repo's folder, and every command for
  the specs repo with the spec folder path the scripts printed; never build a relative `git -C` path by hand.
- **Both, not one instead of the other.** Run the script, read its output, then do your own check as the stage says.
  A script that passes does not replace reading the diff or the table.
