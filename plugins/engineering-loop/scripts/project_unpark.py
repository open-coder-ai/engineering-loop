"""A person's acceptance of a parked item's tests lock (`project_run.py unpark`), read by the driver and the gate.

The acceptance is the item's `tests_accepted` in status.json (the sha256 of its committed tests lock), written through
the driver's save, so the driver's hash record outside the specs repo holds that status.json. It counts only while
status.json is the one the record holds, the lock is the one accepted and the commit is the item's.
"""
import hashlib
import json
import os

import check_tests_locked
import loop_paths

LOCK_NAME = "tests-lock.json"


def state_path(folder):
    """Return the driver's hash record of the project folder (layout 1) or the split folder (layout 2) given.

    A folder that holds split.md is a split: its record is filed under loop_paths.run_key, as project_run.context
    names it. Any other folder is a layout-1 project folder, as before.
    """
    if os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE)):
        parent = os.path.dirname(folder)
        key = loop_paths.run_key({"project": os.path.basename(parent), "folder": parent}, os.path.basename(folder))
        return os.path.join(loop_paths.home(), "project-run", f"{key}.state.json")
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
    return os.path.join(loop_paths.home(), "project-run", f"{os.path.basename(folder)}-{tag}.state.json")


def lock_digest(spec):
    """Return the sha256 of the spec folder's tests lock as committed in the specs repo, when the file on disk is it."""
    try:
        content = check_tests_locked.committed_lock_bytes(os.path.dirname(spec), os.path.basename(spec))
    except check_tests_locked.UnreadableLock:
        return None  # git failed: no digest to accept
    try:
        with open(os.path.join(spec, LOCK_NAME), "rb") as handle:
            disk = handle.read()
    except OSError:
        return None
    same = content is not None and content.replace(b"\r\n", b"\n") == disk.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest() if same else None  # line endings as a checkout writes them


def read_record(path):
    """Return the driver's record as a dict, empty when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def accepted(spec, commit, record=None):
    """Say whether a person accepted this spec folder's committed tests lock for this commit, through the driver.

    status.json must be one the driver's record holds (a hand edit the driver did not write counts for nothing), and
    its item for this folder must name the commit and hold the committed lock's sha256 as tests_accepted.
    """
    folder = os.path.dirname(spec)
    split = os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE))  # layout 2: status.json is the split's own
    try:
        with open(os.path.join(folder, "status.json") if split else os.path.join(folder, "project", "status.json"),
                  "rb") as handle:
            raw = handle.read()
        status = json.loads(raw)
    except (OSError, ValueError):
        return False
    kept = (read_record(record or state_path(folder)).get("files") or {})
    kept = kept.get("status.json") if isinstance(kept, dict) else None
    if not (isinstance(kept, list) and hashlib.sha256(raw).hexdigest() in kept and isinstance(status, dict)):
        return False
    items = status.get("items") if isinstance(status.get("items"), dict) else {}
    entry = next((one for one in items.values() if isinstance(one, dict) and one.get("spec") == os.path.basename(spec)),
                 None)
    digest = lock_digest(spec)
    return bool(entry and commit and digest and str(entry.get("commit") or "").lower() == commit.lower()
                and entry.get("tests_accepted") == digest)


def uncovered(spec, commit, names, repo):
    """Return the files of names that the item's tests lock records no approved change to, ending in the hash they have.

    A person accepts one lock for one commit. That covers an edit to an earlier item's locked test only where this
    lock approves a change to that very file, to the content the commit holds; any other edit stays parked.
    """
    try:
        with open(os.path.join(spec, LOCK_NAME), encoding="utf-8") as handle:
            changes = check_tests_locked.parse_lock(handle.read())["changes"]
    except (OSError, UnicodeDecodeError, check_tests_locked.InvalidLock):
        return list(names)
    approved = {(one["file"], one["to"]) for one in changes if "to" in one and one["reason"]
                and check_tests_locked.approver(one["approved_by"])}
    return [name for name in names if (name, check_tests_locked.digest_at(repo, commit, name)) not in approved]


def approved_lock(spec, name):
    """Return (the sha256 of the item's committed tests lock, its approved changes); raise ValueError when none.

    The lock must be committed in the specs repo as it is on disk, read as a lock, and record an approved change.
    """
    digest = lock_digest(spec)
    if not digest:
        raise ValueError(f"{name}'s tests lock is not committed in the specs repo as it is on disk; commit it, then "
                         "unpark")
    try:
        with open(os.path.join(spec, LOCK_NAME), encoding="utf-8") as handle:
            changes = check_tests_locked.parse_lock(handle.read())["changes"]
    except (OSError, UnicodeDecodeError, check_tests_locked.InvalidLock) as error:
        raise ValueError(f"{name}'s tests lock is not a tests lock: {error}") from error
    approved = [one for one in changes if "to" in one and one["reason"]
                and check_tests_locked.approver(one["approved_by"])]
    if not approved:
        raise ValueError(f"{name}'s tests lock records no approved change to a locked test, so there is nothing to "
                         "accept")
    return digest, approved
