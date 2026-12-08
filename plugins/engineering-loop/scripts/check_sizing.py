"""Check the real diff of a task against the sizing block in plan.md."""
import argparse
import fnmatch
import json
import os
import posixpath
import re
import sys

import loop_folder
import loop_paths
from loop_md import console_replace, git, read_text, stop, untracked

FLAGS = (
    ("public interface", "public_interface"),
    ("data or migration", "data_or_migration"),
    ("config or CI", "config_or_ci"),
)
PATH = re.compile(r"\s*(?:\[\s*(small|full)\s*\]|(small|full))\s*", re.IGNORECASE)  # one bracket pair at most
TASK_HEADING = re.compile(r"^ {0,3}###[ \t]+(T[0-9]+)(?![0-9A-Za-z_])", re.IGNORECASE)
PATTERNS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sizing_patterns.json")


def task_id(line):
    """Return the task ID a '### T01' heading names, upper-cased, in any case and spacing; None for another line."""
    found = TASK_HEADING.match(line)
    return found.group(1).upper() if found else None


def sizing_line(plan_text, task):
    """Return the task's 'Sizing:' line from plan.md."""
    inside = False
    for line in plan_text.splitlines():
        if re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            inside = task_id(line) == task.upper()
        elif inside and "Sizing:" in line:
            return line.split("Sizing:", 1)[1]
    stop(f"plan.md has no task {task} with a 'Sizing:' line")


def parse_block(line):
    """Return the sizing block as a dict: count, files, module, the three flags and the path."""
    facts, _, path = re.sub(r"->", "→", line).partition("→")
    fields = {}
    for part in facts.replace("[", "").replace("]", "").split("·"):
        part = part.strip()
        for key in ("files", "module", *(name for name, _ in FLAGS)):
            if part.lower().startswith(key.lower()):
                fields[key] = part[len(key):].strip()
    missing = [key for key in ("files", "module", *(name for name, _ in FLAGS)) if key not in fields]
    count = re.match(r"\d+", fields.get("files", ""))
    if missing or not count:
        stop(f"sizing block is incomplete (missing: {', '.join(missing) or 'file count'})")
    found = PATH.fullmatch(path)
    if not found:
        stop(f"sizing block path is {path.strip() or 'empty'!r}, not exactly small or full "
             "(write → [small] or → [full])")
    way = (found.group(1) or found.group(2)).lower()
    listed = fields["files"][count.end():].lstrip(": ")
    block = {
        "count": int(count.group()),
        "files": [name.strip(" `") for name in listed.split(",") if name.strip(" `")],
        "module": fields["module"].strip(" `"),
        "path": way,
    }
    for name, key in FLAGS:
        block[key] = not fields[name].lower().startswith("no")
    return block


def changed_files(repo, base, head):
    """Return the files the task changed: base to head, or base to the working tree and untracked non-build files."""
    if loop_folder.mode(repo):
        return loop_folder.changed_files(repo, base, head)
    revisions = [base, head] if head else [base]
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "--end-of-options", *revisions))
    if not head:
        files.update(untracked(repo))
    return sorted(files)


def matches(path, patterns):
    """Say whether the path matches a pattern: by file name, or by trailing path when the pattern has a slash."""
    for pattern in patterns:
        if "/" in pattern:
            if fnmatch.fnmatchcase("/" + path, "*/" + pattern):
                return True
        elif fnmatch.fnmatchcase(posixpath.basename(path), pattern):
            return True
    return False


TEST_NAME = re.compile(
    r"^(test_.*|.*_test\..*|.*_spec\..*|.*\.(test|spec)\..*|[A-Z]\w*Tests?\.(java|kt|scala|cs|swift))$")


DOCUMENT = re.compile(r"\.(md|markdown|rst|txt|adoc)$", re.IGNORECASE)


def is_test(path):
    """Say whether a path is a test file: in a tests folder (tests, test, __tests__, spec), or named like a test.

    One exception: a document under a docs folder that only sits in a spec folder (docs/spec/api.md) is a spec, not a
    test, so it needs no tests lock. Fixtures and documents in any other spec or tests folder stay tests.
    """
    parts = path.split("/")
    folders = set(parts[:-1])
    if folders & {"tests", "test", "__tests__"}:
        return True
    if "spec" in folders:
        return not (DOCUMENT.search(parts[-1]) and folders & {"docs", "doc"})
    return bool(TEST_NAME.match(parts[-1]))


def outside_module(repo, block, files):
    """Return the changed files outside the declared module, or None when the block gives nothing to compare."""
    declared = block["files"]
    module = block["module"].strip("/")
    code_roots = {posixpath.dirname(name) for name in declared if not is_test(name)} - {"", "src", "tests"}
    if module and os.path.isdir(os.path.join(repo, module)):
        code_roots = {module}
    test_roots = {posixpath.dirname(name) for name in declared if is_test(name)} - {""}
    if not declared and not code_roots:
        return None
    outside = []
    for name in files:
        roots = code_roots | test_roots if is_test(name) else code_roots
        if name not in declared and not any((name + "/").startswith(root + "/") for root in roots):
            outside.append(name)
    return outside


def small_line(repo, settings):
    """Return the small-task line from the project's settings file in the specs repo, or 5."""
    if settings is None:
        try:
            settings = loop_paths.resolve(repo)["settings"]
        except loop_paths.NotSet:
            return 5
    if os.path.exists(settings):
        found = re.search(r"Small-task line:\s*\[?(\d+)", read_text(settings))
        if found:
            return int(found.group(1))
    return 5


def check(repo, block, files, patterns, line):
    """Return (findings, notes) for the changed files against the sizing block."""
    findings, notes = [], []
    if len(files) > block["count"]:
        findings.append(f"files: {len(files)} changed, {block['count']} declared")
    outside = outside_module(repo, block, files)
    if outside is None:
        notes.append("module: not checked (the block lists no files and the module is not a folder)")
    elif outside:
        findings.append(f"module: outside '{block['module']}' and the declared files' folders: {', '.join(outside)}")
    for name, key in FLAGS:
        hits = [path for path in files if matches(path, patterns[key])]
        if hits and not block[key]:
            findings.append(f"{name}: declared no, but the diff changes {', '.join(hits)}")
    is_small = block["count"] <= line and not any(block[key] for _, key in FLAGS)
    if block["path"] == "small" and not is_small:
        findings.append(f"path: declared small, but the block's own facts make it full (small-task line: {line})")
    undeclared = [name for name in files if block["files"] and name not in block["files"]]
    source = [name for name in undeclared if not is_test(name)]
    if block["path"] == "small" and source:
        findings.append(f"path: declared small, but the diff changes files the plan does not declare: "
                        f"{', '.join(source)} (escalate or update the plan)")
    if undeclared:
        notes.append(f"changed but not in the declared list: {', '.join(undeclared)}")
    return findings, notes


def main(argv=None):
    """Run the check; exit 0 when inside the block, 1 when exceeded, 2 when it could not be checked."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--patterns", default=PATTERNS_FILE, help="JSON file of path patterns per flag")
    parser.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
    args = parser.parse_args(argv)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    try:
        patterns = json.loads(read_text(args.patterns))
    except ValueError as error:
        stop(f"{args.patterns} is not valid JSON: {error}")
    files = changed_files(args.repo, args.base, args.head)
    findings, notes = check(args.repo, block, files, patterns, small_line(args.repo, args.settings))
    verdict = "EXCEEDED" if findings else "ok"
    print(f"sizing {args.task}: {verdict} (files declared {block['count']}, actual {len(files)})")
    for finding in findings:
        print(f"- {finding}")
    for note in notes:
        print(f"- note: {note}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
