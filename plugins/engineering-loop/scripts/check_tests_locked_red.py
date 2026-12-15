"""The red-record check of check_tests_locked.py lock: every locked non-pin test file needs a recorded red run."""
import os
import re

from collect_run_summary_log import load, log_path


def red_tests(spec_dir, task):
    """Return the `--test` text of every red record the run log holds for the task."""
    events = load(spec_dir) if os.path.exists(log_path(spec_dir)) else []
    return [str(event.get("test", "")) for event in events if event["kind"] == "red" and event.get("task") == task]


def names_file(test, path):
    """Say whether a red record's `--test` text (file and name) belongs to the locked file."""
    head = re.split(r"::|:|\s", test.strip())[0].replace("\\", "/")
    return head == path or head.endswith("/" + path)


def missing_red(spec_dir, task, files, pins):
    """Return the locked files (not pins) that no red record of the task names, sorted."""
    reds = red_tests(spec_dir, task)
    return sorted(name for name in files if name not in pins and not any(names_file(test, name) for test in reds))


def refuse_missing_red(spec_dir, task, files, pins, known):
    """Return 1 after printing the files with no red record, or None when every locked file has one or is a pin.

    A spec folder with no run log at all is not a logged build: nothing was recorded, so nothing is checked.
    """
    if not os.path.exists(log_path(spec_dir)):
        return None
    stray = sorted(set(pins) - set(files))
    if stray:
        print(f"tests locked: REFUSED (--pin names file(s) this lock does not hold: {', '.join(stray)})")
        return 1
    fresh = [name for name in files if name not in known]
    missing = missing_red(spec_dir, task, fresh, set(pins))
    if not missing:
        return None
    print(f"tests locked: REFUSED ({len(missing)} locked test file(s) of {task} have no red record)")
    for name in missing:
        print(f"- {name}")
    print("Run each new test on the code before the change and record its failing line: "
          f"collect_run_summary.py record {spec_dir} red --task {task} --test [file and name] --output [line]. "
          "A pin test (a requirement the spec marks as unchanged behaviour) is named with --pin [file] instead.")
    return 1
