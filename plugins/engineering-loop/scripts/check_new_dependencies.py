"""Refuse a diff that adds a dependency its plan does not name: base to head, against the task's entry in plan.md.

A dependency is named when its name stands in backticks in the task's entry or in the plan's `## Guardrail forecast`
(`requests`, `requests==2.32.0`, `npm install left-pad`); a name in plain prose does not count. Names compare without
case and with - _ . alike. Exit 0: nothing new, or every new one named. Exit 1: one is not named. Exit 2: a manifest
could not be read, or the folder is in folder mode (nothing was checked).
"""
import argparse
import re
import sys

import check_coverage
import check_dependencies
import loop_folder
from check_sizing import changed_files
from loop_md import console_replace, read_text, section

SPAN = re.compile(r"`([^`\n]+)`")
NAME = re.compile(r"@?[\w./-]+")


def normal(name):
    """Return a package name in the one spelling names are compared in."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def named_in(text):
    """Return the package names that stand in backticks in the text, each word of a span without its version."""
    found = set()
    for span in SPAN.findall(text):
        for word in span.split():
            found.update(normal(hit.group()) for hit in NAME.finditer(word[:1] + word[1:].split("@")[0]))
    return found


def plan_names(plan_text, task):
    """Return the names the task's entry and the guardrail forecast put in backticks."""
    entry = "\n".join(check_coverage.task_entry(plan_text, task)) if task else "\n".join(section(plan_text, "Tasks"))
    return named_in(entry + "\n" + "\n".join(section(plan_text, "Guardrail forecast")))


def main(argv=None):
    """Run the check; exit 0 when every added dependency is named, 1 when one is not, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("--task", help="task ID, for example T01 (default: every task's entries)")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    args = parser.parse_args(argv)
    if loop_folder.mode(args.repo):
        print("new dependencies: CANNOT CHECK (folder mode: compared with git only, no manifest was read)")
        return 2
    files = changed_files(args.repo, args.base, args.head)
    added, cannot, _, _ = check_dependencies.check_manifests(args.repo, args.base, args.head, files)
    named = plan_names(read_text(args.plan), args.task)
    unnamed = [(path, name) for path, name in added if normal(name) not in named]
    for path, name in unnamed:
        print(f"NEW DEPENDENCY NOT NAMED IN THE PLAN: {check_dependencies.shown(name, 200)} (added in {path}); "
              "name it in backticks in the task's Do line, or take it out")
    for path, reason in cannot:
        print(f"new dependencies: CANNOT CHECK {path}: {reason}")
    if unnamed:
        return 1
    if cannot:
        return 2
    print(f"new dependencies: pass ({len(added)} added, all named in the plan)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
