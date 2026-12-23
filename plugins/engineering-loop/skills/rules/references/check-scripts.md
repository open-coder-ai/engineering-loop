# Check scripts

Python scripts (standard library only) in `scripts/` at the plugin root, two folders above each stage's
`SKILL.md`, do the work that is exact: `loop_paths.py` says where the specs go, `loop_features.py` reserves a
feature name, `select_checks.py` picks the check packs for a task, and
`check_coverage.py`, `check_sizing.py`, `check_tests_locked.py`, `verify_record.py`, `collect_run_summary.py` and
`loop_gate.py` do the checks. Each stage names the one to run and when; `--help` lists the arguments. The path, the
folders to run from and the exit codes are in the rules `SKILL.md`, "Scripts".
