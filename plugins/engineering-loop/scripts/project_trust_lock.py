"""Judge an item's own tests lock: which changes a person reviews at merge and which park the item."""
import check_tests_locked


def first_lock_hashes(kept, spec, locks):
    """Add to kept[spec] each locked file's hash from the given item locks, oldest first, unless one is kept already.

    The first hash seen for a file is never replaced: it is what the item locked, whatever the specs repo shows later.
    """
    held = kept.setdefault(spec, {})
    for lock in locks:
        for task in lock["tasks"].values():
            for name, value in task["files"].items():
                held.setdefault(name, value)
    return kept


def agent_approved(name):
    """Say whether a change's approver is a reviewing agent check_tests_locked accepts, not a person and not nobody."""
    return bool(name) and check_tests_locked.approver(name) and not check_tests_locked.names_a_person(name)


def chains(changes):
    """Return {file: [the first change's from, then each to]}, in the order the lock records the changes."""
    found = {}
    for change in changes:
        found.setdefault(change["file"], [change["from"]]).append(change.get("to"))
    return found


def reviewed_at_merge(first, lock, committed=None):
    """Return the lock's changes when each is one the person reviews at merge instead of a park, else None.

    Each change keeps its test (a from and a to, never dropped), has a reason and is approved by a reviewing agent;
    each file's changes chain, pass through the hash the driver first recorded for it (and the hash the item first
    committed, when committed names one) and end at the hash the lock now holds. Owner decision 2026-12-03.
    """
    changes = (lock or {}).get("changes") or []
    if not changes or not all("to" in change and not change.get("dropped") and str(change.get("reason")).strip()
                               and agent_approved(change.get("approved_by")) for change in changes):
        return None
    held = check_tests_locked.locked_files(lock)
    for name, hashes in chains(changes).items():
        steps = [change for change in changes if change["file"] == name]
        linked = all(one["to"] == two["from"] for one, two in zip(steps, steps[1:]))
        seen = [value for value in ((committed or {}).get(name),) if value]
        if not linked or held.get(name) != hashes[-1] or first.get(name) not in hashes or \
                any(value not in hashes for value in seen):
            return None
    return [dict(change) for change in changes]


def lock_park(first, lock, accepted, digest, unlocked=(), rewritten=()):
    """Return why an item parks over its own tests lock, else None: a person must look before it is delivered.

    first is {file: the first hash the driver recorded}, lock the item lock as committed (None for none), accepted
    the lock hash a person accepted in status.json and digest the committed lock's hash. A change the lock records
    parks the item unless reviewed_at_merge lists it for the person at merge (an agent approved it, and its chain
    explains every hash), and so do a hash other than the first one recorded that no such change explains, a recorded
    file the lock no longer holds, a test file the item adds or changes that no lock holds (unlocked) and a locked
    hash that is not the file as the item first committed it (rewritten: names, or {name: that first hash}) that no
    such change explains, unless a person accepted exactly this lock.
    """
    if accepted and accepted == digest:
        return None
    found = []
    changes = (lock or {}).get("changes") or []
    firsts = rewritten if isinstance(rewritten, dict) else {}
    listed = reviewed_at_merge(first, lock, firsts) if changes else None
    explained = {change["file"] for change in listed or []}
    if changes and listed is None:
        who = sorted({change.get("approved_by") or "nobody" for change in changes})
        found.append(f"its tests lock records {len(changes)} change(s) to a locked test "
                     f"({', '.join(sorted({change['file'] for change in changes}))}; approved by {', '.join(who)})")
    held = {}
    for task in (lock or {}).get("tasks", {}).values():
        held.update(task["files"])
    moved = sorted(name for name, value in first.items()
                   if name in held and held[name] != value and name not in explained)
    gone = sorted(name for name in first if name not in held)
    rewritten = sorted(name for name in rewritten if not (name in explained and name in firsts))
    if moved:
        found.append(f"a locked test's hash is not the first one the driver recorded ({', '.join(moved)})")
    if gone:
        found.append(f"a test the driver recorded as locked is no longer in the lock ({', '.join(gone)})")
    if rewritten:
        found.append(f"a locked test's hash is not the file as the item first committed it ({', '.join(rewritten)})")
    if unlocked:
        found.append(f"it adds or changes test files no tests lock holds ({', '.join(sorted(unlocked))})")
    return "; ".join(found) or None
