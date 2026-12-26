"""Project lock records, driver entries and folder-mode reads of check_tests_locked.py (H5 split, moved unchanged)."""
import contextlib
import json
import os
import loop_paths
import records_looked
import records_step
from loop_md import read_text, stop
from check_tests_locked_parse import (
    ITEM, InvalidLock, approver, item_of, load_lock, lock_path, locked_files, parse_lock, project_dir_of,
    spec_names, split_of,
)

STATUS = "status.json"


def driver_entries(project_dir):
    """Return {item: entry} from the project's status.json as the driver wrote it, {} when it has none or is not one."""
    path = os.path.join(project_dir, STATUS)
    try:
        items = json.loads(read_text(path)).get("items") if records_looked.there(path) else None
    except (OSError, ValueError, AttributeError, UnicodeDecodeError):
        return {}
    return {name: entry for name, entry in items.items() if isinstance(entry, dict)} if isinstance(items, dict) else {}


def earlier_items(project_dir, before):
    """Return [(spec folder name, item id)] of the items counted as earlier than `before`.

    Layout 1: the numbered spec folders below the number before, with an item.json. Layout 2 has no order, so `before`
    is the feature being checked and every other folder of the split counts: one of them that is not merged yet has
    no test in head, so it is not a finding.
    """
    folder = os.path.abspath(project_dir)
    if split_of(project_dir):
        return [(name, name) for name in spec_names(project_dir) if name != before]
    folder = os.path.dirname(folder)
    found = []
    for number, name in loop_paths.numbered(folder):
        spec = os.path.join(folder, name)
        if number < before and os.path.exists(os.path.join(spec, ITEM)):
            found.append((name, loop_paths.read_item(spec)["item"]))
    return found


def merge_item(project, item_id, spec_lock):
    """Copy an item's lock entries into the project lock; return (entries added, refusal lines)."""
    approved = {}
    for change in spec_lock["changes"]:
        if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"]):
            approved[(change["file"], change["to"])] = change
    added, refused, held = 0, [], locked_files(project)
    for task, body in sorted(spec_lock["tasks"].items()):
        mine = project["tasks"].setdefault(f"{item_id}:{task}", {"files": {}})["files"]
        for name, value in sorted(body["files"].items()):
            if mine.get(name) == value:
                continue
            old, hops = held.get(name), []
            at = value
            while old not in (None, at) and (name, at) in approved and len(hops) <= len(spec_lock["changes"]):
                hops.insert(0, approved[(name, at)])
                at = approved[(name, at)]["from"]
            if old not in (None, value) and at != old:
                refused.append(f"{item_id} {name}: locked by an earlier item with other content, and no approved "
                               "change in the item's lock leads from it")
                continue
            for hop in hops:
                project["changes"].append({"task": f"{item_id}:{task}", "file": name, "from": hop["from"],
                                           "to": hop["to"], "reason": hop["reason"], "approved_by": hop["approved_by"]})
                for other in project["tasks"].values():
                    if name in other["files"]:
                        other["files"][name] = hop["to"]
            mine[name] = value
            held[name] = value
            added += 1
    return added, refused


def save_project_lock(project_dir, project):
    """Write the project lock after checking it is still a tests lock."""
    try:
        parse_lock(json.dumps(project))
    except InvalidLock:
        stop("the project lock would not be a tests lock: a correction does not chain")
    os.makedirs(project_dir, exist_ok=True)
    records_step.write(lock_path(project_dir), json.dumps(project, indent=2, sort_keys=True) + "\n", "project lock")


@contextlib.contextmanager
def record_lock(project_dir):
    """Hold the record lock while a split's project lock is read, merged and written, so two features add in turn.

    Layout 1 has one driver per project and takes none. The lock file sits in the project folder, outside every
    split's approved files.
    """
    if split_of(project_dir) is None:
        yield
        return
    with loop_paths.exclusive(os.path.dirname(os.path.abspath(project_dir)), "the project tests lock"):
        yield


def project_add(args):
    """Copy a merged item's lock entries into the project lock; a no-op when they are all there already."""
    item = item_of(args.spec_dir)
    if item is None:
        stop(f"{args.spec_dir} has no {ITEM}: only an item of a project is added to the project lock")
    if not records_looked.there(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    project_dir = project_dir_of(args.spec_dir)
    with record_lock(project_dir):
        project = load_lock(project_dir)
        added, refused = merge_item(project, item["item"], load_lock(args.spec_dir))
        if added and not refused:
            save_project_lock(project_dir, project)
    if refused:
        print(f"project tests locked: REFUSED ({len(refused)} file(s) of {item['item']} cannot be added)")
        for line in refused:
            print(f"- {line}")
        return 1
    if added:
        print(f"project tests locked: {item['item']} adds {added} entr{'y' if added == 1 else 'ies'} to "
              f"{lock_path(project_dir)}")
    else:
        print(f"project tests locked: {item['item']} already held, nothing added")
    return 0


def merged_specs(project_dir):
    """Return [(spec number, spec folder, item id)] for each item status.json says is merged, in spec order."""
    path = os.path.join(project_dir, STATUS)
    try:
        items = json.loads(read_text(path)).get("items", {}) if records_looked.there(path) else {}
    except (ValueError, AttributeError):
        stop(f"{path} is not a status.json")
    layout2 = split_of(project_dir) is not None
    folder, found = os.path.abspath(project_dir), []
    folder = folder if layout2 else os.path.dirname(folder)
    for item_id, entry in sorted(items.items()):
        name = entry.get("spec") if isinstance(entry, dict) and entry.get("state") == "merged" else None
        if not isinstance(name, str) or os.path.basename(name) != name:
            continue
        number = loop_paths.SPEC_FOLDER.match(name)
        if not layout2 and not number:
            continue
        spec = os.path.join(folder, name)
        if layout2 and not os.path.isdir(spec):
            continue
        if (item_of(spec) or {}).get("item") == item_id:
            found.append((0 if layout2 else int(number.group(1)), spec, item_id))
    return sorted(found)


def project_sync(args):
    """Add the lock entries of every merged item the project lock is missing; a no-op the second time."""
    project_dir = os.path.abspath(args.project_dir)
    total, refused, synced = 0, [], 0
    with record_lock(project_dir):
        project = load_lock(project_dir)
        for _, spec, item_id in merged_specs(project_dir):
            if not records_looked.there(lock_path(spec)):
                continue
            added, problems = merge_item(project, item_id, load_lock(spec))
            total, refused, synced = total + added, refused + problems, synced + bool(added)
        if total and not refused:
            save_project_lock(project_dir, project)
    if refused:
        print(f"project tests locked: REFUSED ({len(refused)} file(s) cannot be added)")
        for line in refused:
            print(f"- {line}")
        return 1
    if total:
        print(f"project tests locked: synced {synced} item(s), {total} entr{'y' if total == 1 else 'ies'} added")
    else:
        print("project tests locked: nothing to add")
    return 0
