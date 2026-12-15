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


def plan_pin_files(spec_dir, task):
    """Return the test files the plan backs as pin tests for the task: its Test files, when one of its requirements
    has a coverage row whose tests column holds a `pin:` case. No plan.md, or no such task, backs nothing."""
    try:
        with open(os.path.join(spec_dir, "plan.md"), encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError):
        return set()
    pinned = set()
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and len(cells) >= 4 and re.fullmatch(r"R\d+", cells[0]) \
                and "pin:" in cells[-1]:
            pinned.add(cells[0])
    block = re.search(rf"^### {re.escape(task)}\b.*?(?=^#{{2,3}} |\Z)", text, re.M | re.S)
    if not block:
        return set()
    wanted = re.search(r"^- Requirements:([^\n·]*)", block.group(0), re.M)
    if not wanted or not pinned & set(re.findall(r"R\d+", wanted.group(1))):
        return set()
    listed = re.search(r"^- Test files:([^\n·]*)", block.group(0), re.M)
    return {name.strip(" `[]") for name in listed.group(1).split(",")} if listed else set()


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
    unbacked = sorted(set(pins) - plan_pin_files(spec_dir, task))
    if unbacked:
        print(f"tests locked: REFUSED (--pin names file(s) the plan does not back as pin tests of {task}: "
              f"{', '.join(unbacked)})")
        print("A pin test is a file in the task's `Test files:` line, with a `pin:` case in the coverage row of one "
              "of the task's requirements (plan.md); fix the plan, or record a red run for the test.")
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
