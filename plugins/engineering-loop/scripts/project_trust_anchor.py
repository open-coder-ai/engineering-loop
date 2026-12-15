"""Check a status read back against the anchor the driver kept: the approval, totals, pin, items and streak."""
import json

ANCHORED = ("sessions", "usd")
EXACT = ("plugin_sha256", "delivered_tip", "outside", "items", "started_at", "streak", "ended", "closed", "shipped",
         "approvals")
LAYOUT_2 = ("ended", "closed", "shipped")  # the keys only a layout-2 split's status holds
ITEM_FACTS = ("state", "commit", "base", "lock_pending")  # each item's, in the anchor


def ended_ok(ended):
    """Say whether an `ended` list is well formed: a list of {feature, state, ended_at} with text in each."""
    keys = ("feature", "state", "ended_at")
    return isinstance(ended, list) and all(
        isinstance(one, dict) and all(isinstance(one.get(key), str) and one[key] for key in keys) for one in ended)


def ended_key(one):
    """Return how an ending sorts: by when it ended, then by feature and state, so no tie depends on position."""
    return one["ended_at"], one["feature"], one["state"]


def derived_streak(ended):
    """Return how many different features, among the most recently ended, all failed or parked; 0 for a merge last.

    A feature counts once however many times it failed (its retries are attempts, not items), and a feature a later
    `retried` (or a resume's `lifted`) entry counts for nothing. The order is by end time, then name and state, so two
    processes that merge one list in either order read one streak.
    """
    counted, retried = set(), set()
    for one in sorted(ended, key=ended_key, reverse=True):
        name = one["feature"]
        if one["state"] in ("retried", "lifted"):
            if name not in counted:
                retried.add(name)
        elif one["state"] not in ("failed", "parked"):
            break
        elif name not in counted and name not in retried:
            counted.add(name)
    return len(counted)


def anchor_of(status):
    """Return the facts the record keeps beside the hashes: the approval, the totals that only grow, the plugin pin,
    each item's state, commit, base and lock_pending, the delivered tip, the ranges outside, the start and streak
    (and, in layout 2, the ended list and the closed and shipped marks), and the approval chain."""
    totals = status.get("totals") or {}
    items = status.get("items") if isinstance(status.get("items"), dict) else {}
    return {"approval": status.get("approval"), **{name: totals.get(name) or 0 for name in ANCHORED},
            "plugin_sha256": status.get("plugin_sha256"), "delivered_tip": status.get("delivered_tip"),
            "outside": status.get("outside") or [], "started_at": totals.get("started_at"),
            "streak": status.get("streak"),  # layout 2 below: a hand edit cannot clear a close or drop a failure
            **{key: json.loads(json.dumps(status.get(key))) for key in LAYOUT_2},  # copies, not the status's own
            "approvals": json.loads(json.dumps(status.get("approvals"))),  # the chain: a hand-written one is refused
            "items": {name: [entry.get(key) for key in ITEM_FACTS] for name, entry in items.items()
                      if isinstance(entry, dict)}}


def anchor_problem(status, anchor):
    """Return why a status read back does not match the record the driver kept, else None.

    The approval must be the one recorded, and no total that only grows may be lower than recorded.
    """
    if not isinstance(anchor, dict):
        return "the driver's record holds no anchor for it"
    totals = status.get("totals") or {}
    if anchor.get("approval") != status.get("approval"):
        return "its approval hash is not the one the driver recorded"
    lower = [name for name in ANCHORED if (totals.get(name) or 0) < (anchor.get(name) or 0)]
    if lower:
        return f"its {', '.join(lower)} are lower than the driver recorded"
    if "ended" in status:  # layout 2: the streak is derived from the ended list, never a counter a hand edit sets
        if not ended_ok(status["ended"]) or status.get("streak") != derived_streak(status["ended"]):
            return "its streak is not the one its ended list gives"
    seen = anchor_of(status)
    differ = [name for name in EXACT if json.dumps(seen[name], sort_keys=True) != json.dumps(anchor.get(name),
                                                                                             sort_keys=True)]
    if differ:
        return f"its {', '.join(differ)} differ from what the driver recorded"
    return None
