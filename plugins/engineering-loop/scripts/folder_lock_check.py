"""Folder mode's project_lock_problems and history_of (FM-4c), the same names check_tests_locked.py has for git.

The same findings, in the same words, from the live folder or a snapshot instead of the working tree or a commit.
A plain specs folder keeps no versions of a lock, so history_of answers with none: what a lock dropped or edited
since an earlier version is not detected here (best-effort, as folder mode is).
"""
import os
import re

import check_tests_locked as locked
import folder_backend
import folder_lock
import loop_folder

FULL = re.compile(r"^[0-9a-f]{64}$")


class NoHistory:
    """The History of a plain specs folder: no earlier version of any lock, and none that could not be read."""

    locks, shallow = [], False

    def locks_of(self, folder):
        """Return no versions: nothing keeps them."""
        return []

    def unreadable_in(self, folder):
        """Say whether a version could not be read: there are none."""
        return False

    def items_of(self, folder):
        """Return no versions of an item.json."""
        return []


def history_of(spec_dir):
    """Return the History of the project folder a spec folder is in: an empty one, as nothing keeps its versions."""
    return NoHistory()


def committed_lock(folder, spec):
    """Return the tests lock a spec folder holds in the specs folder now, None when there is none; UnreadableLock."""
    content = folder_lock.lock_bytes(os.path.join(folder, spec))
    try:
        return locked.parse_lock(content) if content is not None else None
    except (locked.InvalidLock, UnicodeDecodeError) as error:
        raise locked.UnreadableLock(str(error)) from error


def merged_later(chain, at, entry):
    """Say whether an item is recorded merged at a snapshot of the chain that is newer than snapshot `at`."""
    commit = entry.get("commit")
    return (entry.get("state") == "merged" and isinstance(commit, str) and chain.has(commit)
            and chain.entry(commit)["n"] > at)


def excused_absences(chain, at, absent, owners, entries):
    """Return the absent locked files whose every owner merged after snapshot `at`, when no snapshot up to it held them.

    The folder form of "not yet here": a feature cut before that item merged, catching up.
    """
    found = set()
    for name in absent:
        mine = owners.get(name, [])
        if mine and all(merged_later(chain, at, entries.get(item) or {}) for item, _ in mine):
            values = {value for _, value in mine}
            if not any(chain.digest(ref, name) in values for ref in chain.upto(at)):
                found.add(name)
    return found


def item_merged(chain, at, entry, name, files):
    """Say whether an earlier item is merged into snapshot `at`: status.json says so, or a test it locked reached it.

    A locked hash the file already had at the snapshot the driver recorded as the item's base was there before the
    item, so only the hashes new since then count.
    """
    if entry.get("state") == "merged" and entry.get("spec") == name:
        return True
    base = entry.get("base")
    if isinstance(base, str) and FULL.fullmatch(base) and chain.has(base):
        files = {path: value for path, value in files.items() if chain.digest(base, path) != value}
    return any(chain.digest(ref, path) == value for ref in chain.upto(at) for path, value in files.items())


def unlocked_merged_items(chain, at, project_dir, before):
    """Return finding lines for earlier items merged into snapshot `at` whose tests are not in the project lock."""
    folder = os.path.abspath(project_dir)
    folder = folder if locked.split_of(project_dir) else os.path.dirname(folder)
    data, found, entries = locked.project_lock(project_dir)[0], [], locked.driver_entries(project_dir)
    for name, item_id in locked.earlier_items(project_dir, before):
        try:
            kept = committed_lock(folder, name)
        except locked.UnreadableLock:
            found.append(f"{item_id} ({name}) has a committed tests lock that cannot be read, so whether its "
                         "tests reached this head cannot be told; a person restores it")
            continue
        if not kept or not item_merged(chain, at, entries.get(item_id) or {}, name, locked.locked_files(kept)):
            continue
        for task, body in sorted(kept["tasks"].items()):
            held = data["tasks"].get(f"{item_id}:{task}", {}).get("files", {}) if data else {}
            if any(file not in held for file in body["files"]):
                found.append(f"{item_id} ({name}) is merged but its tests are not in the project lock: "
                             f"run project-add {name}")
                break
    return found


def project_lock_problems(repo, project_dir, head=None, before=None):
    """Return the finding lines for earlier items' locked tests that differ in the folder now or at snapshot `head`."""
    data, bad = locked.project_lock(project_dir)
    if bad:
        return [bad]
    root, state = folder_lock.where(repo)
    chain = folder_lock.Chain(state)
    if head:
        files, unreadable, at = chain.files(head), folder_backend.unreadable_of(chain.entry(head)), chain.number[head]
    else:
        (files, unreadable), at = loop_folder.live(root, state), chain.newest()
    found = locked.dropped_from_lock(project_dir, history=history_of(project_dir), repo=repo)
    wanted, corrections, owners = locked.locked_files(data), locked.approved_corrections(project_dir), {}
    for key, body in data["tasks"].items():
        for name, value in body["files"].items():
            owners.setdefault(name, []).append((key.split(":", 1)[0], value))
    for name in sorted(wanted):
        if name in unreadable:
            raise folder_lock.Refused(f"{name} is a file that cannot be read, so it was not checked")
    nows = {name: files[name]["sha256"] if name in files else None for name in sorted(wanted)}
    excused = excused_absences(chain, at, [name for name, now in nows.items() if now is None], owners,
                               locked.driver_entries(project_dir))
    for name, value in sorted(wanted.items()):
        if nows[name] is None:
            if name not in excused:
                found.append(f"{name} is no longer a regular file, and an earlier item locked it in the project lock")
        elif nows[name] not in locked.accepted_hashes(value, corrections.get(name, [])):
            found.append(f"{name} differs from the project tests lock: an earlier item locked it, and no approved "
                         "correction records the change")
    return found + (unlocked_merged_items(chain, at, project_dir, before) if before else [])
