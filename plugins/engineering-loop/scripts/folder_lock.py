"""Folder mode's tests-lock reads (FM-4c): what project_run.py asks git, answered from the chained snapshots.

A snapshot is named by its chain entry hash (project_folder). Best-effort, as folder mode is: a locked file's hash is
the sha256 of its bytes when a snapshot was taken, so an edit made and undone between two snapshots is not seen, and a
lock is "committed" only as the file the specs folder holds now (a plain specs folder keeps no versions of it).
The git-mode answers are never routed here: active() is false for a production repo that is in git.
"""
import functools
import os

import check_sizing
import check_tests_locked
import folder_backend
import folder_context
import loop_paths
import project_unpark

LOCK = "tests-lock.json"


class Refused(Exception):
    """A read could not be answered; project_run.py replaces this with its own Refused."""


def where(repo):
    """Return (real folder, snapshot store) of a recorded folder-mode folder, or None when repo is not one."""
    try:
        found = folder_context.recorded(loop_paths, repo)
    except (loop_paths.NotSet, loop_paths.CannotCheck):
        return None
    return (found[0], found[1]["state"]) if found and isinstance(found[1].get("state"), str) else None


def active(ctx):
    """Say whether the driver's production repo is a recorded plain folder, so its lock reads come from snapshots."""
    return bool(ctx.get("production")) and where(ctx["production"]) is not None


def folder_form(call):
    """Decorate a driver read that asks git: in a recorded folder the function of the same name here answers it."""
    @functools.wraps(call)
    def read(ctx, *args):
        return globals()[call.__name__](ctx, *args) if active(ctx) else call(ctx, *args)
    return read


def project_lock_problems(repo, project_dir, head=None, before=None):
    """Return the finding lines for earlier items' locked tests that differ in the folder now or at snapshot `head`."""
    import folder_lock_check  # it imports this module

    return folder_lock_check.project_lock_problems(repo, project_dir, head, before)


def lock_dir(ctx, spec):
    """Return the folder that holds the project tests lock for an item's spec folder (as project_run.lock_folder)."""
    return ctx["project_dir"] if ctx.get("layout") == 2 else os.path.join(os.path.dirname(spec), "project")


def lock_bytes(spec):
    """Return the bytes of a spec folder's tests lock as the specs folder holds them, None when there is none."""
    try:
        with open(os.path.join(spec, LOCK), "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refused(f"the tests lock in {spec} cannot be read: {error.strerror or error}") from error


class Chain:
    """The snapshot chain of one store, read once; a snapshot is named by its entry hash."""

    def __init__(self, state):
        """Read the log; a log that cannot be read is a refusal."""
        self.state, self.cache = state, {}
        try:
            self.entries = folder_backend.chain(state)
        except folder_backend.Stop as error:
            raise Refused(f"the snapshot chain cannot be read: {error}") from error
        self.number = {name: entry["n"] for name, entry in self.entries}

    def has(self, ref):
        """Say whether the chain holds an entry of that hash."""
        return ref in self.number

    def entry(self, ref):
        """Return the chain entry named ref; a name the chain does not hold is a refusal (shortened or rewritten)."""
        if ref not in self.number:
            raise Refused(f"the snapshot chain holds no entry {str(ref)[:12]}: it was shortened or rewritten")
        return self.entries[self.number[ref] - 1][1]

    def newest(self):
        """Return the number of the newest snapshot, 0 for an empty chain."""
        return len(self.entries)

    def files(self, ref):
        """Return the manifest {path: info} of the snapshot named ref."""
        if ref not in self.cache:
            try:
                self.cache[ref] = folder_backend.manifest_of(self.state, self.entry(ref))
            except folder_backend.Stop as error:
                raise Refused(f"the snapshot store cannot be read: {error}") from error
        return self.cache[ref]

    def digest(self, ref, name):
        """Return the sha256 of a file in a snapshot, None when it is not there; refuse when it could not be read."""
        info = self.files(ref).get(name)
        if info is None and name in folder_backend.unreadable_of(self.entry(ref)):
            raise Refused(f"{name} could not be read when snapshot {self.number[ref]} was taken, so it was not checked")
        return info["sha256"] if isinstance(info, dict) else None

    def upto(self, at):
        """Return the hashes of the snapshots numbered 1..at, oldest first."""
        return [name for name, entry in self.entries if entry["n"] <= at]

    def span(self, tip, commit):
        """Return the hashes after tip up to commit, oldest first: tip..commit; refuse a commit older than the tip."""
        first, last = self.number.get(tip), self.number.get(commit)
        if first is None or last is None:
            self.entry(tip if first is None else commit)
        if last < first:
            raise Refused(f"snapshot {last} is older than the project tip, snapshot {first}")
        return [name for name, entry in self.entries if first < entry["n"] <= last]

    def touched(self, tip, commit, kinds=("added", "removed", "modified")):
        """Return the sorted paths between two snapshots by kind, and the paths unreadable in the newer one.

        An unreadable file counts as touched: whether it changed cannot be told.
        """
        old, new = self.files(tip), self.files(commit)
        found = dict(zip(("added", "removed", "modified"), folder_backend.compare(old, new)))
        names = {name for kind in kinds for name in found[kind]}
        return sorted(names | set(folder_backend.unreadable_of(self.entry(commit)))) if self.span(tip, commit) else []


def uncovered(chain, spec, commit, names):
    """Return the files of names that the item's tests lock records no approved change to, as project_unpark does."""
    try:
        with open(os.path.join(spec, LOCK), encoding="utf-8") as handle:
            changes = check_tests_locked.parse_lock(handle.read())["changes"]
    except (OSError, UnicodeDecodeError, check_tests_locked.InvalidLock):
        return list(names)
    approved = {(one["file"], one["to"]) for one in changes if "to" in one and one["reason"]
                and check_tests_locked.approver(one["approved_by"])}
    return [name for name in names if (name, chain.digest(commit, name)) not in approved]


def locked_test_changed(ctx, spec, tip, commit):
    """Return the first project-locked file the item's range changes, else None (snapshots tip to commit)."""
    lock, bad = check_tests_locked.project_lock(lock_dir(ctx, spec))
    if bad:
        raise Refused(bad)
    chain = Chain(where(ctx["production"])[1])
    held = check_tests_locked.locked_files(lock)
    changed = [name for name in chain.touched(tip, commit) if name in held]
    if changed and project_unpark.accepted(spec, commit, ctx.get("state")):
        changed = uncovered(chain, spec, commit, changed)  # only what that lock approves
    return changed[0] if changed else None


def unlocked_tests(ctx, spec, lock, tip, commit):
    """Return the test files the item's range adds or changes that no tests lock holds."""
    project, bad = check_tests_locked.project_lock(lock_dir(ctx, spec))
    if bad:
        raise Refused(bad)
    chain = Chain(where(ctx["production"])[1])
    held = {**check_tests_locked.locked_files(project), **check_tests_locked.locked_files(lock or {"tasks": {}})}
    return [name for name in chain.touched(tip, commit, ("added", "modified"))
            if check_sizing.is_test(name) and name not in held]


def first_committed(ctx, lock, tip, commit):
    """Return {locked file: its first content} for each locked file whose lock hash is not its content at the first
    snapshot of tip..commit that adds or changes it: a lock rewritten after the test was snapshotted."""
    chain, found = Chain(where(ctx["production"])[1]), {}
    span = chain.span(tip, commit)
    for name, value in sorted(check_tests_locked.locked_files(lock or {"tasks": {}}).items()):
        before, seen = chain.digest(tip, name), []
        for ref in span:
            now = chain.digest(ref, name)
            if now != before:
                seen.append(now)  # a snapshot that changes or deletes it
            before = now
        first = next((digest for digest in seen if digest), None)  # a snapshot that deletes it holds no content
        if first and first != value:
            found[name] = first
    return found
