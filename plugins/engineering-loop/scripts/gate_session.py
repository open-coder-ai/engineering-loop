"""The specs repo of an item session, which the item commits and pushes on its default branch (rules, "Committing the
specs repo"): read only from the session's launch environment and the person's saved links, never from the checkout."""
import os

import loop_paths


def own_specs(start):
    """Return, as real paths, the specs repo ENGINEERING_LOOP_SPECS names and the one the person's saved link gives the
    production repo the session works in (start); both may be absent."""
    found = set()
    named = os.environ.get(loop_paths.ENV_SPECS)
    if named:
        found.add(os.path.realpath(os.path.expanduser(named)))
    try:
        root = loop_paths.production_root(start) if start else None
        saved = loop_paths.load() if root else {}
        entry = (saved["projects"].get(loop_paths.project_key(root)) or loop_paths.saved_by_folder(saved, root)) \
            if root else {}
        linked = (entry or {}).get("specs") or (saved.get("default") if root else None)
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        linked = None
    if linked:
        found.add(os.path.realpath(os.path.expanduser(str(linked))))
    return found


def is_own_specs(where, start):
    """Say whether the repo at where is the item session's own specs repo."""
    try:
        top = loop_paths.production_root(where)
    except (OSError, ValueError):
        return False
    return top is not None and top in own_specs(start)
