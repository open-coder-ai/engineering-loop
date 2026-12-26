"""Read a split's approval chain from its status.json: every approval a run ran under, in order, ending at the pin."""
import hashlib
import json
import os
import re

import records_looked

HASH = re.compile(r"[0-9a-f]{64}\Z")
STATUS = "status.json"
ITEM = "item.json"


class ChainError(ValueError):
    """The approvals a status holds are not a chain that ends at its approval."""


def chain(status):
    """Return the entries [{n, hash, by, at, amendment}] in order; no `approvals` is one entry, the pin."""
    pin, entries = status.get("approval"), status.get("approvals")
    if entries is None:
        if not (isinstance(pin, str) and HASH.fullmatch(pin)):
            raise ChainError("status.json holds no approval")
        return [{"n": 1, "hash": pin, "by": None, "at": None, "amendment": None}]
    if not isinstance(entries, list) or not entries or not all(isinstance(one, dict) for one in entries):
        raise ChainError("status.json's approvals is not a list of entries")
    for at, one in enumerate(entries, 1):
        if type(one.get("n")) is not int or one["n"] != at or not (isinstance(one.get("hash"), str)
                                                                    and HASH.fullmatch(one["hash"])):
            raise ChainError(f"approvals entry {at} is not numbered {at} with a sha256 hash")
    if len({one["hash"] for one in entries}) != len(entries):
        raise ChainError("status.json's approvals names one approval twice")
    if entries[-1]["hash"] != pin:
        raise ChainError("status.json's last approvals entry is not its approval (the pin)")
    return entries


def contents(status):
    """Return the set of approved contents the run ran under."""
    return {one["hash"] for one in chain(status)}


def number_of(status, content):
    """Return the number of the chain entry holding this content, or None when it is outside the chain."""
    return next((one["n"] for one in chain(status) if one["hash"] == content), None)


def merged(status):
    """Return the names of the items the status shows merged."""
    items = status["items"]
    return {name for name, item in items.items() if isinstance(item, dict) and item.get("state") == "merged"}


def read_json(path):
    """Return a JSON file's object, or None when it is absent or not an object."""
    try:
        with records_looked.text(path) as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def split_status(split):
    """Return a split folder's status.json when it has a readable one with items, else None (an unstarted split)."""
    found = read_json(os.path.join(split, STATUS))
    return found if found and isinstance(found.get("items"), dict) else None


def reserved_content(feature_folder):
    """Return the split_content the feature's item.json holds, or None when it has none."""
    found = read_json(os.path.join(feature_folder, ITEM)) or {}
    return found.get("split_content") if isinstance(found.get("split_content"), str) else None


def allowed_for(folder):
    """Return the contents a feature folder's approval may name: the chain when its split's status shows it merged.

    None for any other feature (and for a split with no status or a malformed chain): it is judged against the split
    as approved now, as before.
    """
    status = split_status(os.path.dirname(folder))
    if status is None or os.path.basename(folder) not in merged(status):
        return None
    try:
        return contents(status)
    except ChainError:
        return None


def own_spec(folder):
    """Say whether the split's status shows this feature as one whose run writes its own spec.md.

    The flag is set when the feature is approved (project_run), so it is true before the feature merges: the run's
    own spec stage needs it then. A caller that must also know the feature merged asks allowed_for (merged only).
    """
    status = split_status(os.path.dirname(folder))
    items = status.get("items") if isinstance(status, dict) else None
    item = items.get(os.path.basename(folder)) if isinstance(items, dict) else None
    return bool(item.get("own_spec")) if isinstance(item, dict) else False


def content_of(text):
    """Return the approved content of an approval.json's text (the hash of its files map), None when it holds none."""
    try:
        files = json.loads(text).get("files")
    except (ValueError, AttributeError):
        return None
    if not isinstance(files, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                              and HASH.fullmatch(value) for key, value in files.items()):
        return None
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def plain(value):
    """Return a value as one line of single spaces, so it cannot break the record's line."""
    return " ".join(str(value).split())


def approvals_line(status):
    """Return the record's line listing every approval in order, or None when the chain has one entry."""
    entries = chain(status)
    if len(entries) < 2:
        return None
    shown = [f"{one['n']} {one['hash'][:12]} by {plain(one.get('by') or 'unknown')} at "
             f"{plain(one.get('at') or 'unknown')}" + (f" (amendment {plain(one['amendment'])})"
                                                      if one.get("amendment") else "") for one in entries]
    return "- Approvals in order: " + "; ".join(shown)
