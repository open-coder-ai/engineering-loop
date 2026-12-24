"""Refuse a diff that adds a dependency its plan does not name: base to head, against the task's entry in plan.md.

A dependency is named when its name stands in backticks in the task's entry or in the plan's `## Guardrail forecast`
(`requests`, `requests==2.32.0`, `npm install left-pad`); a name in plain prose does not count. Names compare without
case and with - _ . alike. A package that one manifest drops and another of the same ecosystem takes, from the same
source, has moved and is not new.

A changed manifest of a kind this check does not read (pom.xml, build.gradle, Gemfile, ...; not a lockfile) stops
nothing: the output says no code read it, and the reviewer reads its added lines for new packages.

Exit 0: nothing new, or every new one named. Exit 1: one is not named. Exit 2: a manifest could not be read, or the
folder is in folder mode (nothing was checked).
"""
import argparse
import os
import re
import sys

import check_coverage
import check_dependencies
import loop_folder
from check_sizing import changed_files, is_test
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


def unread(notes, files, repo, head):
    """Return (path, why) for each changed manifest whose packages no code read: why is None for a kind with no
    reader, else what kept a reader from it. A deleted one adds nothing."""
    found = []
    for note in notes:
        path, _, why = note.partition(": ")
        if why == "not a supported format":
            if check_dependencies.is_lockfile(path) or is_test(path) or removed(repo, head, path):
                continue
            found.append((path, None))
        elif why in ("limit", "not a regular file", "in a build-output folder, not read") and path in files:
            found.append((path, why))
    return found


def removed(repo, head, path):
    """Return whether the change leaves no file at path."""
    try:
        if head:
            return check_dependencies.bytes_at_revision(repo, head, path) is None
        return not os.path.lexists(os.path.join(repo, path))
    except check_dependencies.CannotCheck:
        return False


def comparable(kind, name):
    """Return (ecosystem, name) as two manifests of one ecosystem are compared."""
    if kind in ("requirements", "pyproject.toml"):
        return "python", check_dependencies.python_name(name)
    return kind, name


def installed(path, data):
    """Return {(ecosystem, name): origin} of what a manifest installs: not an npm override, and nothing from a
    constraints file. The origin is "" for the registry, else the URL, git or path the package comes from."""
    kind = check_dependencies.manifest_kind(path)
    if data is None or path.rsplit("/", 1)[-1].casefold().startswith("constraints"):
        return {}
    text, sources = check_dependencies.text_of(data, path), {}
    names = check_dependencies.parse_dependencies(path, text, [], sources)
    if kind == "package.json":
        specs = check_dependencies.package_json_specs(text)
        return {(kind, name): spec if check_dependencies.NON_REGISTRY_SPEC.match(spec) else ""
                for name, spec in specs.items()}
    by_name = {comparable(kind, name): source or "" for name, source in sources.items()}
    return {comparable(kind, name): by_name.get(comparable(kind, name), "") for name in names}


def split_moved(repo, base, head, files, added, notes):
    """Return (new (path, name) pairs, moved ones, [(path, reason)] that could not be compared).

    A manifest added beside a deleted one, which the reader leaves uncompared, has every name counted here."""
    try:
        renames = check_dependencies.manifest_move_info(repo, base, head)[0]
    except check_dependencies.CannotCheck:
        renames = {}
    skipped = {note.partition(": ")[0] for note in notes if note.endswith(": moved manifest not compared")}
    removed, origins, cannot, added = set(), {}, [], list(added)
    for path in sorted(files):
        if check_dependencies.manifest_kind(path) is None or is_test(path):
            continue
        try:
            old_data, new_data = check_dependencies.read_manifest_pair(repo, base, head, path, renames.get(path))
            old, new = installed(path, old_data), installed(path, new_data)
            if path in skipped:
                added += [(path, name) for name in
                          sorted(check_dependencies.manifest_additions(path, None, new_data))]
        except (check_dependencies.CannotCheck, check_dependencies.NotChecked) as error:
            if path in skipped:
                cannot.append((path, str(error)))
            continue
        removed.update((*key, origin) for key, origin in old.items() if key not in new)
        origins.update({(path, *key): origin for key, origin in new.items() if key not in old})
    fresh, gone = [], []
    for path, name in added:
        key = comparable(check_dependencies.manifest_kind(path), name)
        moved = (path, *key) in origins and (*key, origins[(path, *key)]) in removed
        (gone if moved else fresh).append((path, name))
    return fresh, gone, cannot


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
    added, cannot, _, notes = check_dependencies.check_manifests(args.repo, args.base, args.head, files)
    added, gone, failed = split_moved(args.repo, args.base, args.head, files, added, notes)
    cannot += failed
    notes = [note for note in notes if not note.endswith(": moved manifest not compared")]
    named = plan_names(read_text(args.plan), args.task)
    unnamed = [(path, name) for path, name in added if normal(name) not in named]
    for path, name in unnamed:
        print(f"NEW DEPENDENCY NOT NAMED IN THE PLAN: {check_dependencies.shown(name, 200)} (added in {path}); "
              "name it in backticks in the task's Do line, or take it out")
    for path, name in gone:
        print(f"new dependencies: {check_dependencies.shown(name, 200)} moved to {path}, not new")
    for path, reason in cannot:
        print(f"new dependencies: CANNOT CHECK {path}: {reason}")
    missed = unread(notes, files, args.repo, args.head)
    blocked = [(path, why) for path, why in missed if why]
    for path, why in blocked:
        print(f"new dependencies: CANNOT CHECK {path}: {why}")
    skipped = [path for path, why in missed if not why]
    for path in skipped:
        print(f"new dependencies: NOT CHECKED by code: {path}; the reviewer reads its added lines for new packages")
    for note in notes:
        if note.partition(": ")[0] not in {path for path, _ in missed}:
            print(f"new dependencies: not checked: {note}")
    if unnamed:
        return 1
    if cannot or blocked:
        return 2
    rest = f"; {len(skipped)} manifest not read" if skipped else ""
    print(f"new dependencies: pass ({len(added)} added in the manifests read, all named in the plan{rest})")
    return 0


def in_manifests(repo):
    """Return the names every manifest of the working tree installs, as they are compared, and their addresses."""
    from gate_base import git  # here: the command line of this check needs nothing of the gate's
    listed = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", check=False) or ""
    found = set()
    for path in listed.split("\0"):
        if not path or check_dependencies.manifest_kind(path) is None:
            continue
        try:
            with open(os.path.join(repo, path), "rb") as handle:
                held = installed(path, handle.read())
        except (OSError, check_dependencies.CannotCheck, check_dependencies.NotChecked):
            continue
        found.update(normal(name) for _, name in held)
        found.update(origin for origin in held.values() if origin)
    return found


def unnamed(repo, plan_text, names):
    """Return the packages of these that neither the plan (any task, or the forecast) nor a manifest names."""
    planned, held = plan_names(plan_text, None), in_manifests(repo)

    def known(name):
        """Say whether the name, or a go module it lies in, is named."""
        if name in held or normal(name) in planned | held:
            return True
        return "." in name.partition("/")[0] and any(normal(name).startswith(module + "/") for module in held)

    return [name for name in names if not known(name)]


if __name__ == "__main__":
    sys.exit(main())
