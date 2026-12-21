"""Print a task's declared and actual file counts: the sizing block in plan.md against its real diff."""
import argparse
import fnmatch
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
    r"^(test_.*|tests?\.\w+|.*[_.-]tests?\..*|.*_spec\..*|.*\.(test|spec|cy|e2e)\..*"
    r"|[A-Z]\w*Tests?\.(java|kt|scala|cs|swift))$")
TEST_FOLDERS = {"tests", "test", "__tests__", "t", "__mocks__"}  # compared in lower case; also any `*_tests`
DOCUMENT = re.compile(r"\.(md|markdown|rst|txt|adoc)$", re.IGNORECASE)


def is_test(path):
    """Say whether a path is a test file: in a tests folder (tests, test, t, spec, ...), or named like a test.

    The one classifier of the plugin (verify_record_form.looks_like_test calls it). Folder names are compared without
    case, so SwiftPM's and .NET's Tests/ count, and so do `*_tests` folders, Perl's t/ and __mocks__. One exception:
    a document under a docs folder that only sits in a spec folder (docs/spec/api.md) is a spec, not a test, so it
    needs no tests lock. Fixtures and documents in any other spec or tests folder stay tests.
    """
    parts = path.replace("\\", "/").split("/")
    folders = {part.lower() for part in parts[:-1]}
    if folders & TEST_FOLDERS or any(folder.endswith("_tests") for folder in folders):
        return True
    if "spec" in folders:
        return not (DOCUMENT.search(parts[-1]) and folders & {"docs", "doc"})
    return bool(TEST_NAME.match(parts[-1]))


def notes_for(block, files):
    """Return the changed files the plan's sizing block does not list, as one note, or nothing."""
    undeclared = [name for name in files if block["files"] and name not in block["files"]]
    return [f"changed but not in the declared list: {', '.join(undeclared)}"] if undeclared else []


def main(argv=None):
    """Print the fact line; exit 0, or 2 when it could not be read. Judging the line is the reader's."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--quick", action="store_true",
                        help="the quick path: exit 1 when the task is not small or the diff is more than declared")
    args = parser.parse_args(argv)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    files = changed_files(args.repo, args.base, args.head)
    print(f"sizing {args.task}: files declared {block['count']}, actual {len(files)}")
    notes = notes_for(block, files)
    for note in notes:
        print(f"- note: {note}")
    if not args.quick:
        return 0
    import check_size_quick  # lazily: it imports this module's parser
    more = ([f"the diff has {len(files)} files, more than the {block['count']} declared"]
            if len(files) > block["count"] else [])
    refused = check_size_quick.block_findings(block) + more + notes
    for why in refused:
        print(f"- quick path refused: {why}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
