"""List a task's real diff for the sizing reviewer, and verify the answer file it writes."""
import argparse
import fnmatch
import json
import posixpath
import re
import sys

import loop_folder
from loop_md import console_replace, git, read_text, stop, untracked

FLAGS = (
    ("public interface", "public_interface"),
    ("data or migration", "data_or_migration"),
    ("config or CI", "config_or_ci"),
)
PATH = re.compile(r"\s*(?:\[\s*(small|full)\s*\]|(small|full))\s*", re.IGNORECASE)  # one bracket pair at most
TASK_HEADING = re.compile(r"^ {0,3}###[ \t]+(T[0-9]+)(?![0-9A-Za-z_])", re.IGNORECASE)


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


def show(name):
    """Return a path on one line: control characters escaped, so a hostile name cannot forge a line."""
    return re.sub(r"[\x00-\x1f\x7f]", lambda found: f"\\x{ord(found.group()):02x}", name)


def verify(answer, task, block, files):
    """Return the problems with the reviewer's answer: the facts the code reads must match what it wrote."""
    if not isinstance(answer, dict):
        return ["the answer is not a JSON object"]
    problems = []
    for key, want in (("task", task.upper()), ("declared", block["count"]), ("actual", len(files)),
                      ("path", block["path"])):
        if answer.get(key) != want:
            problems.append(f"{key} is {answer.get(key)!r}, the code reads {want!r}")
    if answer.get("verdict") not in ("ok", "exceeded"):
        problems.append(f"verdict is {answer.get('verdict')!r}, not ok or exceeded")
    for key in ("findings", "notes"):
        if not isinstance(answer.get(key), list) or not all(isinstance(line, str) for line in answer[key]):
            problems.append(f"{key} is not a list of lines")
    if not problems and bool(answer["findings"]) != (answer["verdict"] == "exceeded"):
        problems.append("verdict does not follow findings")
    return problems


def main(argv=None):
    """Print the changed files; with --check, verify the reviewer's JSON (exit 1 exceeded, 2 not checkable)."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--check", metavar="FILE", help="the sizing reviewer's answer: verify it, print its verdict")
    args = parser.parse_args(argv)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    files = changed_files(args.repo, args.base, args.head)
    if not args.check:
        print(f"sizing {args.task}: files declared {block['count']}, actual {len(files)}")
        for name in files:
            print(f"{show(name)}\t{'test' if is_test(name) else 'source'}")
        return 0
    try:
        answer = json.loads(read_text(args.check))
    except ValueError as error:
        stop(f"{args.check} is not valid JSON: {error}")
    problems = verify(answer, args.task, block, files)
    if problems:
        stop(f"{args.check} does not match the diff: {'; '.join(problems)}")
    print(f"sizing {args.task}: {'EXCEEDED' if answer['findings'] else 'ok'} "
          f"(files declared {block['count']}, actual {len(files)})")
    for finding in answer["findings"]:
        print(f"- {show(finding)}")
    for note in answer["notes"]:
        print(f"- note: {show(note)}")
    return 1 if answer["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
