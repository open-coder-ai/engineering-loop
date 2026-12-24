"""Refuse a change to a lint, formatter, type-checker or test-runner config the task's plan entry does not declare."""
import argparse
import fnmatch
import json
import os
import sys

from check_dependencies import CannotCheck, NotChecked
from check_sizing import parse_block, sizing_line
from check_tool_configs_attributes import hidden_source
from check_tool_configs_git import blob_at, bytes_at_head, changes
from check_tool_configs_match import declared_matcher
from check_tool_configs_parts import what_changed
from loop_md import console_replace, read_text, shown, stop

CONFIGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tool_configs.json")
MAX_LISTED_FILES = 2000  # listed, undeclared files read in one run; past it the rest is reported, never read
MAX_SHOWN = 20


def load_configs(path):
    """Return (name patterns, section rules, skipped folder names) from the data file, or stop when it is not usable."""
    try:
        data = json.loads(read_text(path))
        return (tuple(name.casefold() for name in data["names"]), dict(data["sections"]),
                frozenset(name.casefold() for name in data["skip_folders"]))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        stop(f"{path} is not a usable tool config list: {error}")


def listed(path, names, sections, skipped):
    """Return 'name' when the whole file counts, the section rule when part of it does, or None."""
    segments = path.casefold().split("/")
    if any(folder in skipped for folder in segments[:-1]):
        return None
    if any(fnmatch.fnmatchcase(segments[-1], pattern) for pattern in names):
        return "name"
    return sections.get(segments[-1])
















def pair_moves(repo, base, files, relevant):
    """In a working-tree compare git shows a move as a delete and an untracked file: join equal ones into a rename."""
    deleted = [entry for entry in files if entry[0] == "D" and relevant(entry[1])][:MAX_LISTED_FILES]
    added = [entry for entry in files if entry[0] == "A" and relevant(entry[2])][:MAX_LISTED_FILES]
    if not deleted or not added:
        return files
    contents = {}
    for entry in added:
        contents.setdefault(bytes_at_head(repo, None, entry[2]), []).append(entry)
    joined = []
    for gone in deleted:
        match = contents.get(blob_at(repo, base, gone[1]))
        if match:
            joined.append((gone, match.pop()))
    for gone, new in joined:
        files.remove(gone)
        files.remove(new)
        files.append(("R", gone[1], new[2]))
    return files






















def check(repo, base, head, files, declared, names, sections, skipped):
    """Return (refusals, cannot-check reasons, count of listed files read) for the changes."""
    refused, cannot, read_count = [], [], 0
    declares, _ = declared_matcher(declared, repo)
    for status, old_path, new_path in files:
        rule_old, rule_new = (listed(path, names, sections, skipped) for path in (old_path, new_path))
        if (rule_old is None and rule_new is None) or declares(old_path) or declares(new_path):
            continue
        if read_count >= MAX_LISTED_FILES:
            cannot.append(f"more than {MAX_LISTED_FILES} listed config files changed: the rest were not read")
            break
        read_count += 1
        try:
            old = None if status == "A" else blob_at(repo, base, old_path)
            new = None if status == "D" else bytes_at_head(repo, head, new_path)
            what = what_changed(rule_old, rule_new, status, old_path, new_path, old, new)
        except (CannotCheck, NotChecked) as error:
            cannot.append(f"{new_path}: {error}")
            continue
        if what:
            refused.append((new_path, what))
    return refused, cannot, read_count


def main(argv=None):
    """Run the check; exit 0 when every changed config is declared, 1 when one is not, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--configs", default=CONFIGS_FILE, help="JSON file naming the config files and sections")
    args = parser.parse_args(argv)
    repo = os.path.abspath(args.repo)
    names, sections, skipped = load_configs(args.configs)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    try:
        files = changes(repo, args.base, args.head)
        hiding = hidden_source(repo, args.base, args.head, files)
        if not args.head:
            files = pair_moves(repo, args.base, files, lambda path: listed(path, names, sections, skipped))
    except CannotCheck as error:
        stop(str(error))
    refused, cannot, read_count = check(repo, args.base, args.head, files, block["files"], names, sections, skipped)
    if not refused and not cannot and not hiding:
        print(f"tool configs {args.task}: pass ({read_count} undeclared listed file(s) in the diff, none altered)")
        return 0
    print(f"tool configs {args.task}: {'REFUSED' if refused or hiding else 'COULD NOT CHECK'}")
    for path, what in hiding[:MAX_SHOWN]:
        print(shown(f"- {path}: {what}; take the mark out: a person makes this change, a task does not"))
    for entry in declared_matcher(block["files"], repo)[1]:
        print(shown(f"- note: the declared entry {entry!r} names no file; declare the files"))
    for path, what in refused[:MAX_SHOWN]:
        print(shown(f"- {path}: {what}; the sizing block of {args.task} does not list it; add it to a plan task, or "
                    "leave it"))
    if len(refused) > MAX_SHOWN:
        print(f"- {len(refused) - MAX_SHOWN} more files not shown ({len(refused)} in all)")
    for reason in cannot[:MAX_SHOWN]:
        print(shown(f"- cannot check {reason}"))
    if len(cannot) > MAX_SHOWN:
        print(f"- {len(cannot) - MAX_SHOWN} more files not shown ({len(cannot)} in all)")
    return 1 if refused or hiding else 2


if __name__ == "__main__":
    sys.exit(main())
