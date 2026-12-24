"""Which rules files of a project a lean run's builder reads: none that links outside the project."""
import json
import os

from loop_md import read_text


def lean_table():
    """Return lean.json, which stands beside this module."""
    return json.loads(read_text(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean.json")))


def spelled(repo, path):
    """Return the file at this repo path as the disk spells it, whatever the case asked for, or ''."""
    folder, _, name = path.rpartition("/")
    try:
        there = sorted(os.listdir(os.path.join(repo, folder)))
    except OSError:
        return ""
    found = next((one for one in there if one.lower() == name.lower()), "")
    full = f"{folder}/{found}" if folder else found
    return full if found and os.path.isfile(os.path.join(repo, full)) else ""


def leaves(repo, path):
    """Say whether a file of the project is a link to somewhere outside it."""
    inside = os.path.join(os.path.realpath(repo), "")
    return not os.path.realpath(os.path.join(repo, path)).startswith(inside)


def candidates(files=()):
    """Return the paths a rules file may stand at: the root's for agents, a named file's folders', contributors'."""
    rules = lean_table()["rules"]
    first = [name for name in rules["root"] if "contributing" not in name.lower()]
    nested = [f"{folder}/{name}" for one in files for folder in folders_above(one) for name in rules["nested"]]
    return first + nested + [name for name in rules["root"] if name not in first]


def linked_out(repo, files=()):
    """Return the rules files that link outside the project: they are not read."""
    found = dict.fromkeys(filter(None, (spelled(repo, path) for path in candidates(files))))
    return [path for path in found if leaves(repo, path)]


def folders_above(name):
    """Return the folders between a named file and the root, nearest first; none for a path that leaves the repo."""
    parts = name.strip().strip("`").replace("\\", "/").split("/")
    if ".." in parts or os.path.isabs(name.strip()) or ":" in parts[0]:
        return []
    parts = [part for part in parts[:-1] if part not in ("", ".")]
    return ["/".join(parts[:depth]) for depth in range(len(parts), 0, -1)]


def rule_names(repo, files=()):
    """Return the rules files to read, in the order of `candidates`; none that links outside the project."""
    found = dict.fromkeys(filter(None, (spelled(repo, path) for path in candidates(files))))
    return [path for path in found if not leaves(repo, path)][:lean_table()["rules"]["most"]]
