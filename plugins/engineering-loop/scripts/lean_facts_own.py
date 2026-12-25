"""A digest of the loop's own files that concern this run, and of its scripts: the tests may change neither."""
import hashlib
import importlib
import json
import os

import loop_paths

NAMES = ("points", "choice", "flags", "facts", "reader", "tries", "step", "pr")
LARGEST = 4 * 1024 * 1024
COUNTS = "hook-seen.json"
SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def files(folder, depth=4):
    """Return the files under a folder, not into a repository, a cache or the driver's records."""
    found = []
    for where, subfolders, names in os.walk(folder):
        deep = os.path.relpath(where, folder).count(os.sep) >= depth
        subfolders[:] = [] if deep else [name for name in subfolders if name not in ("__pycache__", "project-run")
                                         and not os.path.exists(os.path.join(where, name, ".git"))]
        found += [os.path.join(where, name) for name in names]
    return sorted(found)


def read(path):
    """Return a file's bytes, or None when it cannot be read or is too large to be a record."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(LARGEST + 1)
    except OSError:
        return None
    return data if len(data) <= LARGEST else None


def mine(value, spec, repo):
    """Return the parts of a record that are this run's: entries keyed by it, and records that name its spec."""
    found = []
    if isinstance(value, dict):
        if spec in value.values():
            return [value]
        for key, each in value.items():
            found += [[key, each]] if key in (spec, repo) else mine(each, spec, repo)
    elif isinstance(value, list):
        for each in value:
            found += mine(each, spec, repo)
    return found


def records(spec, repo):
    """Return this run's records in the loop's home, as text that changes when they do."""
    found = []
    for path in files(loop_paths.home()):
        if os.path.basename(path) == COUNTS:  # the guard counts every call, also the lead's while the check runs
            continue
        data = read(path)
        if data is None:
            continue
        try:
            parts = mine(json.loads(data), spec, repo)
        except (ValueError, RecursionError):
            parts = ["unreadable"] if spec.encode() in data or path.endswith(".json") else []
        if parts:
            found.append([os.path.relpath(path, loop_paths.home()), parts])
    return json.dumps(found, sort_keys=True)


def lean_record(spec):
    """Return the run's record through its own reader, "" while this plugin has none."""
    try:
        record = importlib.import_module("lean_record")
    except ImportError:
        return ""
    try:
        return json.dumps([record.get(spec, name) for name in NAMES], sort_keys=True, default=str)
    except SystemExit:
        return "unreadable"


def digest(spec, repo, *folders):
    """Return the digest of this run's records, the plugin's scripts and the further folders of the loop's own."""
    spec, repo = os.path.realpath(spec), os.path.realpath(repo)
    total = hashlib.sha256((records(spec, repo) + lean_record(spec)).encode("utf-8", "surrogateescape"))
    for folder in (SCRIPTS, *folders):
        for path in files(folder):
            data = read(path)
            total.update(f"\0{os.path.relpath(path, folder)}\0".encode("utf-8", "surrogateescape"))
            total.update(b"?" if data is None else hashlib.sha256(data).digest())
    return total.hexdigest()
