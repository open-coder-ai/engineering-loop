"""Refuse a change to a lint, formatter or type-checker config that the task's plan entry does not declare."""
import argparse
import fnmatch
import json
import os
import posixpath
import sys

import check_dependencies
from check_dependencies import CannotCheck, NotChecked
from check_sizing import changed_files, parse_block, sizing_line
from loop_md import console_replace, read_text, stop

CONFIGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tool_configs.json")
MAX_LISTED_FILES = 200  # more listed config files than this changed in one task: say so, never read them all
MAX_SHOWN = 20


def load_configs(path):
    """Return (name patterns, section rules) from the data file, or stop when it cannot be read."""
    try:
        data = json.loads(read_text(path))
        return tuple(name.casefold() for name in data["names"]), dict(data["sections"])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        stop(f"{path} is not a usable tool config list: {error}")


def listed(path, names, sections):
    """Return 'name' when the whole file counts, the section rule when part of it does, or None."""
    base = posixpath.basename(path).casefold()
    if any(fnmatch.fnmatchcase(base, pattern) for pattern in names):
        return "name"
    return sections.get(base)


def toml_part(text, dotted):
    """Return the TOML table at a dotted name, or None when absent."""
    node = check_dependencies.parse_toml(text)
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def ini_parts(text, patterns):
    """Return {section header: its non-blank, non-comment lines} for the sections that match a pattern."""
    found, current = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            current = name if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns) else None
            if current is not None:
                found[current] = []
        elif current is not None and line and not line.startswith(("#", ";")):
            found[current].append(line)
    return found


def parts_of(rule, text, path):
    """Return the counted parts of a shared file as comparable values."""
    if text is None:
        return {}
    if "toml" in rule:
        return {name: toml_part(text, name) for name in rule["toml"]}
    if "json" in rule:
        data = check_dependencies.parse_json(text)
        if not isinstance(data, dict):
            raise CannotCheck(f"{path} is not a JSON object")
        return {key: data.get(key) for key in rule["json"]}
    return ini_parts(text, rule["ini"])


def read_pair(repo, base, head, path):
    """Return the file's bytes at the base and at the head (or the working tree); None for a missing side."""
    old = check_dependencies.bytes_at_revision(repo, base, path)
    try:
        new = check_dependencies.bytes_at_revision(repo, head, path) if head else \
            check_dependencies.bytes_in_worktree(repo, path)
    except NotChecked as error:
        raise CannotCheck(f"{path}: {error}") from error
    return old, new


def changed_what(rule, repo, base, head, path):
    """Return a short phrase for what changed in a listed file, or '' when nothing that counts did."""
    old, new = read_pair(repo, base, head, path)
    if old == new:
        return ""
    if rule == "name":
        return "added" if old is None else "deleted" if new is None else "changed"
    old_text = None if old is None else check_dependencies.text_of(old, path)
    new_text = None if new is None else check_dependencies.text_of(new, path)
    before, after = parts_of(rule, old_text, path), parts_of(rule, new_text, path)
    names = sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))
    return "changed " + ", ".join(names) if names else ""


def check(repo, base, head, files, declared, names, sections):
    """Return (refusals, cannot-check reasons, count of listed files read) for the changed files."""
    refused, cannot, read = [], [], 0
    for path in files:
        rule = listed(path, names, sections)
        if rule is None or path in declared:
            continue
        if read >= MAX_LISTED_FILES:
            cannot.append(f"more than {MAX_LISTED_FILES} listed config files changed; read the diff yourself")
            break
        read += 1
        try:
            what = changed_what(rule, repo, base, head, path)
        except (CannotCheck, NotChecked) as error:
            cannot.append(f"{path}: {error}")
            continue
        if what:
            refused.append((path, what))
    return refused, cannot, read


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
    names, sections = load_configs(args.configs)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    declared = {name.removeprefix("./") for name in block["files"]}
    refused, cannot, read = check(repo, args.base, args.head, changed_files(repo, args.base, args.head), declared,
                                  names, sections)
    if not refused and not cannot:
        print(f"tool configs {args.task}: ok ({read} undeclared listed file(s) in the diff, none altered)")
        return 0
    print(f"tool configs {args.task}: {'REFUSED' if refused else 'COULD NOT CHECK'}")
    for path, what in refused[:MAX_SHOWN]:
        print(f"- {path}: {what}, and no declared file of {args.task} names it; add it to a plan task, or leave it")
    if len(refused) > MAX_SHOWN:
        print(f"- {len(refused) - MAX_SHOWN} more files not shown ({len(refused)} in all)")
    for reason in cannot[:MAX_SHOWN]:
        print(f"- cannot check {reason}")
    return 1 if refused else 2


if __name__ == "__main__":
    sys.exit(main())
