"""What the change's own diff says: files nobody asked for, secrets, guard findings, new packages, signals."""
import re

import check_dependencies
import check_new_dependencies
import guard_scan
import select_checks
from gate_base import git
from lean_facts_tree import is_side
from select_checks_areas import areas_of_diff, load_areas, sensitive_paths

LEAK_PACK = {"checks": ["secrets/credential-pattern", "secrets/secret-file-name"], "mode": "enforce",
             "unscanned": "fail"}
SIGNALS = {"api": "public", "data": "data", "security": "security", "dependencies": "package"}


def unsaid(changed, expected):
    """Return the changed files that no entry of the points' Files line covers; the tests' own are not asked for."""
    wanted = [entry.strip(" `./").replace("\\", "/") for entry in expected.split(",")]
    wanted = [entry for entry in wanted if entry and entry.lower() != "none"]

    def covered(path):
        return any(path == entry or path.endswith("/" + entry) or path.startswith(entry.rstrip("/") + "/")
                   for entry in wanted)

    return [path for path in changed if not is_side(path) and not covered(path)]


def said(item):
    """Return one finding as a line: the file, the line and a fixed message, never the value."""
    return f"{item.file}:{item.line}: {item.message}"


def scans(repo, base, commit):
    """Return (secrets, guard findings as "error: ..." or "warning: ...")."""
    change = guard_scan.changed_files(repo, base, commit)[0]
    secrets = [said(item) for item in guard_scan.scan(change, LEAK_PACK)]
    found = []
    for pack in guard_scan.load_index(guard_scan.INDEX).values():
        items, outcome, why = guard_scan.run_pack(change, pack)
        if outcome == "error":
            found.append(f"warning: the guard pack {pack['id']} could not run: {why}")
        found += [f"{'error' if item.severity == 'blocker' else 'warning'}: {said(item)}" for item in items
                  if item.check not in LEAK_PACK["checks"]]
    return secrets, found


def packages(repo, base, commit, request):
    """Return the packages the change adds that the request does not name."""
    files = sorted(git(repo, "diff", "--name-only", "--no-renames", "-z", base, commit).split("\0"))
    files = [name for name in files if name]
    added, cannot, _, notes = check_dependencies.check_manifests(repo, base, commit, files)
    added, _, failed = check_new_dependencies.split_moved(repo, base, commit, files, added, notes)
    wanted = [(path, name) for path, name in added
              if not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", request, re.I)]
    return [f"{name} ({path})" for path, name in wanted] + [f"not checked: {path}: {why}"
                                                            for path, why in [*cannot, *failed]]


def signals(repo, base, commit, settings, added):
    """Return the signals of the diff: public, data, security, package."""
    areas = areas_of_diff(load_areas(select_checks.AREAS_FILE), repo, base, commit, sensitive_paths(repo, settings))
    found = {SIGNALS[name] for name in areas if name in SIGNALS}
    if added:
        found.add("package")
    return [name for name in ("public", "data", "security", "package") if name in found]


def added_lines(repo, base, commit, changed):
    """Return the words of the lines the change adds outside its tests."""
    paths = [path for path in changed if not is_side(path)]
    if not paths:
        return set()
    out = git(repo, "diff", "--no-renames", "--no-ext-diff", "--no-textconv", "-U0", base, commit, "--",
              *(f":(top,literal){path}" for path in paths[:500]))
    return set(re.findall(r"[A-Za-z_]\w*", "\n".join(line[1:] for line in out.splitlines() if line.startswith("+"))))
