"""Submodules of a lean run: their files go into the check's clean copy; a change inside one stops the run.

A small run commits in the project alone, so what is written inside a submodule would be left out without a word.
No git runs inside a submodule: its settings can start programs. Its files are only read.
"""
import hashlib
import os
import shutil

import lean_facts_origin as origin
from gate_base import git

MOST_FILES, MOST_BYTES = 20_000, 200 * 1024 * 1024  # of all submodules together; more cannot be watched
SKIPPED = origin.NOISE | set(origin.DEPENDENCIES)


def paths(repo):
    """Return the submodules HEAD holds."""
    out = git(repo, "ls-tree", "-r", "-z", "--full-tree", "HEAD", check=False) or ""
    return [entry.split("\t", 1)[1] for entry in out.split("\0") if entry.startswith("160000 ")]


def files(folder):
    """Yield the files and links below a folder, git's own, caches, dependencies and build output left out."""
    for where, subfolders, names in os.walk(folder):
        links = [name for name in subfolders if os.path.islink(os.path.join(where, name))]
        subfolders[:] = sorted(name for name in subfolders if name not in SKIPPED and name not in links)
        for name in sorted(names + links):
            if name != ".git" and name not in SKIPPED and not name.endswith((".pyc", ".log")):
                yield os.path.join(where, name)


def digest(repo):
    """Return {submodule: hash of its files}, or None when there are too many to read."""
    found, count, size = {}, 0, 0
    for module in paths(repo):
        folder, whole = os.path.join(repo, module), hashlib.sha256()
        for path in files(folder):
            link = os.path.islink(path)
            if not link and not os.path.isfile(path):
                continue
            count, size = count + 1, size + (0 if link else os.path.getsize(path))
            if count > MOST_FILES or size > MOST_BYTES:
                return None
            whole.update(os.path.relpath(path, folder).encode("utf-8", "surrogateescape") + b"\0")
            if link:
                whole.update(os.readlink(path).encode("utf-8", "surrogateescape"))
            else:
                with open(path, "rb") as handle:
                    whole.update(hashlib.sha256(handle.read()).digest())
        found[module] = whole.hexdigest()
    return found


def refusal(repo):
    """Return why no small run can check or watch this project's submodules, or None."""
    if empty := [module for module in paths(repo) if module not in filled(repo)]:
        return (f"submodules are not supported while one has no files here, and {', '.join(empty)} has none. Run "
                "`git submodule update --init --recursive`, then ask again")
    if digest(repo) is not None:
        return None
    return (f"the submodules hold more than {MOST_FILES} files or {MOST_BYTES // 1024 // 1024} MB, so a small run "
            "cannot see whether one is changed; take the full path on a checkout without them")


def changed(ctx):
    """Keep what the submodules held when the run opened; return those that hold something else now."""
    import lean_record  # here: the record loads the gate's own modules
    held, now = lean_record.get(ctx.spec, "modules"), digest(ctx.repo)
    if held is None:
        lean_record.put(ctx.spec, "modules", now or {})
        return []
    return sorted(name for name in {*held, *(now or {})} if held.get(name) != (now or {}).get(name))


def fill_copy(repo, tree):
    """Give the clean copy each submodule's files as they are here; a link that leaves its submodule stays out."""
    for module in paths(repo):
        folder = os.path.join(repo, module)
        real = os.path.realpath(folder)
        for path in files(folder):
            target = os.path.join(tree, module, os.path.relpath(path, folder))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.islink(path):
                to = os.readlink(path)
                if not os.path.isabs(to) and os.path.realpath(path).startswith(real + os.sep):
                    os.symlink(to, target)
            elif os.path.isfile(path):
                shutil.copy2(path, target)


def filled(repo):
    """Return the submodules that hold files here, which the check's copies were given."""
    return [module for module in paths(repo) if next(files(os.path.join(repo, module)), None)]
