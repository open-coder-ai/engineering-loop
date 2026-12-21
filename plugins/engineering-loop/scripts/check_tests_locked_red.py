"""The red-record check of check_tests_locked.py lock: every locked non-pin test file needs a recorded red run."""
import ast
import hashlib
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


HELPER_STATEMENTS = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef,
                     ast.ClassDef)


def is_helper_file(data):
    """Say whether a test file's bytes hold no test: Python that parses, whose only top-level statements are imports,
    assignments, defs, classes and a docstring, and in which no function or assigned name starts with "test"."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError):
        return False
    for statement in tree.body:
        docstring = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
        if not (docstring or isinstance(statement, HELPER_STATEMENTS)):
            return False
    for node in ast.walk(tree):
        names = [node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) \
            else []
        for target in targets:
            names += target_names(target, adds_test(node, tree) if node in tree.body else None)
        if any(name.lower().startswith("test") for name in names):
            return False
    return True


def adds_test(node, tree):
    """Return a function that says whether an attribute target of this top-level assignment adds a test: the class is
    a TestCase, or the value is a function or lambda. `Cfg.test_mode = True` on a plain class sets data."""
    functions = {each.name for each in tree.body if isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef))}
    cases = {each.name for each in tree.body if isinstance(each, ast.ClassDef) and any(
        (getattr(base, "id", None) or getattr(base, "attr", "")).endswith("TestCase") for base in each.bases)}
    value = getattr(node, "value", None)
    callable_value = isinstance(value, ast.Lambda) or (isinstance(value, ast.Name) and value.id in functions)

    def counts(target):
        return callable_value or (isinstance(target.value, ast.Name) and target.value.id in cases)
    return counts


def target_names(target, attributes):
    """Return the names an assignment target binds. `attributes` is None inside a function (an attribute there is
    data: `self.test_dir = ...`), else adds_test's answer for an attribute target."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Attribute):
        return [target.attr] if attributes and attributes(target) else []
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in target_names(each, attributes)]
    if isinstance(target, ast.Starred):
        return target_names(target.value, attributes)
    return []


def locked_helpers(files, read):
    """Return the locked files that are helpers: read(name) gives the bytes that were hashed, and only a read that
    matches the locked hash counts, so what was parsed is what is locked."""
    found = set()
    for name, digest in files.items():
        data = read(name)
        if data is not None and hashlib.sha256(data).hexdigest() == digest and is_helper_file(data):
            found.add(name)
    return found


def missing_red(spec_dir, task, files, pins, helpers=()):
    """Return the locked files (not pins, not helpers) that no red record of the task names, sorted."""
    reds = red_tests(spec_dir, task)
    return sorted(name for name in files if name not in pins and name not in helpers
                  and not any(names_file(test, name) for test in reds))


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
        if line.lstrip().startswith("|") and len(cells) >= 3 and re.fullmatch(r"R\d+", cells[0]) \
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


def refuse_missing_red(spec_dir, task, files, pins, known, read=lambda name: None):
    """Return 1 after printing the files with no red record, or None when every locked file has one, is a pin or
    holds no test (a helper, locked by its hash alone: read(name) gives its bytes).

    A spec folder with no run log at all is not a logged build: nothing was recorded, so nothing is checked,
    except on the quick path, which requires the red run.
    """
    import quick_record  # here, not at the top: quick_record imports modules that import this one

    if not os.path.exists(log_path(spec_dir)) and not quick_record.is_quick(spec_dir):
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
    helpers = locked_helpers({name: files[name] for name in fresh if name not in pins}, read)
    missing = missing_red(spec_dir, task, fresh, set(pins), helpers)
    if not missing:
        return None
    print(f"tests locked: REFUSED ({len(missing)} locked test file(s) of {task} have no red record)")
    for name in missing:
        print(f"- {name}")
    print("Run each new test on the code before the change and record its failing line: "
          f"collect_run_summary.py record {spec_dir} red --task {task} --test [file and name] --output [line]. "
          "A pin test (a requirement the spec marks as unchanged behaviour) is named with --pin [file] instead. "
          "A file with no test function (a helper) needs no red record.")
    return 1
