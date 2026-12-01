"""A person's acceptance of a parked item's approved tests lock (`project_run.py unpark`), read by the driver and gate.

The acceptance names the item's spec folder, its commit and the blob of its tests lock. It is kept in the driver's
hash record, outside the specs repo, and holds only while the commit and the committed lock are those the person saw.
"""
import hashlib
import json
import os
import subprocess

import check_tests_locked
import loop_paths

LOCK_NAME = "tests-lock.json"
GIT_TIMEOUT = 120


def state_path(folder):
    """Return the driver's hash record of the project whose project folder this is, as project_run.context names it."""
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
    return os.path.join(loop_paths.home(), "project-run", f"{os.path.basename(folder)}-{tag}.state.json")


def git(folder, *args):
    """Return git's stripped output in a folder, or None when it fails."""
    try:
        done = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def lock_blob(spec):
    """Return the blob of the spec folder's tests lock when it is committed in the specs repo as it is on disk."""
    path = os.path.join(spec, LOCK_NAME)
    if not os.path.isfile(path):
        return None
    kept = git(spec, "rev-parse", "--verify", "--quiet", f"HEAD:./{LOCK_NAME}")
    disk = git(spec, "hash-object", "--", LOCK_NAME)
    return kept if kept and kept == disk else None


def read_record(path):
    """Return the driver's record as a dict, empty when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def accepted(spec, commit, record=None):
    """Say whether a person unparked this spec folder's commit with its tests lock exactly as committed now."""
    record = read_record(record or state_path(os.path.dirname(spec)))
    entry = (record.get("unparked") or {}).get(os.path.basename(spec)) if isinstance(record.get("unparked"),
                                                                                   dict) else None
    if not (isinstance(entry, dict) and commit and entry.get("commit") == commit.lower() and entry.get("lock")):
        return False
    return entry["lock"] == lock_blob(spec)


def approved_lock(spec, name):
    """Return (the blob of the item's tests lock, its approved changes); raise ValueError when there is none to accept.

    The lock must be committed in the specs repo as it is on disk, read as a lock, and record an approved change.
    """
    blob = lock_blob(spec)
    if not blob:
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
    return blob, approved
