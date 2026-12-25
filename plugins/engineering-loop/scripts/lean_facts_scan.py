"""What the change's own diff says: files nobody asked for, secrets, guard findings, new packages, signals."""
import re

import check_dependencies
import check_new_dependencies
import guard_scan
import select_checks
from gate_base import git
from guard_checks import action_use, lock_update
from lean_end_facts import PLUGIN, SCRIPTS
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
    return f"{item.file}{f':{item.line}' if item.line else ''}: {item.message}"


def doubted(item, files):
    """Return (why a finding stands, what a lock file's own packages line says): "" for a lock file that only updates
    packages from the project's own registry and for one newer tag of an action the workflow used, None for the rest."""
    file = files.get(item.file)
    if file and item.check == "supply-chain/lockfile-without-manifest":
        why, fresh, scripts = lock_update.doubt(file, [path for one in files.values()
                                                       for path in (one.path, one.old_path) if path])
        return why, [f"{name} ({file.path})" for name in fresh] + ([f"{SCRIPTS}{file.path}"] if scripts else [])
    if file and item.check == "supply-chain/unpinned-action":
        return action_use.doubt(file), []
    return None, []


def scans(repo, base, commit):
    """Return (secrets, guard findings as "error: ..." or "warning: ...", the packages a lock file alone brings)."""
    change = guard_scan.changed_files(repo, base, commit)[0]
    files, brought = {file.path: file for file in change}, []
    secrets = [said(item) for item in guard_scan.scan(change, LEAK_PACK)]
    found = []
    for pack in guard_scan.load_index(guard_scan.INDEX).values():
        items, outcome, why = guard_scan.run_pack(change, pack)
        if outcome == "error":
            found.append(f"warning: the guard pack {pack['id']} could not run: {why}")
        for item in (item for item in items if item.check not in LEAK_PACK["checks"]):
            why, fresh = doubted(item, files)
            brought += fresh
            level = "error" if item.severity == "blocker" and why != "" else "warning"
            found.append(f"{level}: {PLUGIN}{said(item)}{f'; {why}' if why else ''}")
    return secrets, found, brought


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
