"""Lock and manifest parsing, names and approved changes of check_tests_locked.py (H5 split, moved unchanged)."""
import json
import os
import re
import unicodedata
import loop_paths
import records_looked
from loop_md import read_text, stop

LOCK = "tests-lock.json"
PROJECT = "project"
ITEM = "item.json"  # in a spec folder: it belongs to an item of a project
REPAIR_NAME = re.compile(r"^repair-[1-9][0-9]*\Z")
CODE_WRITERS = ("implementer", "builder", "orchestrator", "testauthor")
APPROVERS = ("revieweragent", "securityrevieweragent", "verifieragent")
SHA256 = re.compile(r"[0-9a-f]{64}")
CHANGE_FIELDS = {"task", "file", "from", "to", "reason", "approved_by"}
DROP_FIELDS = CHANGE_FIELDS - {"to"} | {"dropped"}


def split_of(spec_dir):
    """Return the layout-2 split folder a folder is or is in (it holds split.md), None for a layout-1 spec folder."""
    spec = os.path.abspath(spec_dir)
    here = os.path.isfile(os.path.join(spec, loop_paths.SPLIT_FILE))
    above = os.path.isfile(os.path.join(os.path.dirname(spec), loop_paths.SPLIT_FILE))
    if here and above:
        stop(f"{spec} holds {loop_paths.SPLIT_FILE} and is inside a split: it is not clear which is the split")
    return spec if here else os.path.dirname(spec) if above else None


def feature_of(spec_dir):
    """Return the feature (or repair item) name of a folder inside a split, None outside one; stop on a bad name."""
    split = split_of(spec_dir)
    if split is None or split == os.path.abspath(spec_dir):
        return None
    name = os.path.basename(os.path.abspath(spec_dir))
    if not (loop_paths.FEATURE_NAME.match(name) or REPAIR_NAME.match(name)):
        stop(f"{spec_dir} is in a split but is named {name!r}, which is neither a feature name nor repair-N")
    return name


def lock_path(spec_dir):
    """Return the path of the kept tests lock in a spec folder."""
    return os.path.join(spec_dir, LOCK)


class InvalidLock(ValueError):
    """A tests lock is not exactly what 'lock' writes."""


def unique_keys(pairs):
    """Return the object a JSON object reads as; InvalidLock when a key is there twice."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise InvalidLock("a key is there twice")
    return found


def plain_path(name):
    """Say whether a locked path is a plain relative path: no absolute, drive, '.', '..' or empty part, no control."""
    return (isinstance(name, str) and "\\" not in name and not re.match(r"[A-Za-z]:", name)
            and not any(part in ("", ".", "..") for part in name.split("/"))
            and not any(ord(char) < 32 or ord(char) == 127 for char in name))


def valid_change(change):
    """Say whether a change entry is exactly what 'lock' writes: a changed file, or a dropped one with dropped true."""
    if not isinstance(change, dict):
        return False
    dropped = change.get("dropped")
    if set(change) == DROP_FIELDS:
        return dropped is True and all(isinstance(value, str) for key, value in change.items() if key != "dropped")
    return set(change) == CHANGE_FIELDS and all(isinstance(value, str) for value in change.values())


def chain_broken(tasks, changes):
    """Return the files whose changes do not chain: each 'from' is the hash before it, the last 'to' is held now."""
    expected, broken = {}, []
    for change in changes:
        name = change["file"]
        if expected.get(name) not in (None, change["from"]):
            broken.append(name)
        expected[name] = change.get("to")
    for name, value in expected.items():
        held = {task["files"][name] for task in tasks.values() if name in task.get("files", {})}
        if value is not None and held and held != {value}:
            broken.append(name)
    return sorted(set(broken))


def parse_lock(content):
    """Return the one reading of a tests lock, {'tasks': {task: {'files': {path: sha256}}}, 'changes': [...]}."""
    try:
        data = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content,
                          object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as error:
        raise InvalidLock("not JSON this reader accepts") from error
    changes = data.get("changes", []) if isinstance(data, dict) else None
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if (not isinstance(tasks, dict) or not set(data) <= {"tasks", "changes"} or not isinstance(changes, list)
            or not all(valid_change(change) for change in changes)):
        raise InvalidLock("the top level is not a lock")
    for held in tasks.values():
        files = held.get("files") if isinstance(held, dict) and set(held) == {"files"} else None
        if not isinstance(files, dict) or not all(
                plain_path(name) and isinstance(value, str) and SHA256.fullmatch(value)
                for name, value in files.items()):
            raise InvalidLock("a task does not hold a files object of path and sha256")
    if chain_broken(tasks, changes):
        raise InvalidLock("the changes do not chain from the first locked hash to the one held now")
    return {"tasks": tasks, "changes": changes}


def parse_manifest(content):
    """Return {path: sha256} from a hand-over manifest, exactly what 'record' writes; InvalidLock when it is not."""
    try:
        data = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content,
                          object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as error:
        raise InvalidLock("not JSON this reader accepts") from error
    files = data.get("files") if isinstance(data, dict) and set(data) == {"files"} else None
    if not isinstance(files, dict) or not all(
            plain_path(name) and isinstance(value, str) and SHA256.fullmatch(value) for name, value in files.items()):
        raise InvalidLock("the top level is not a manifest")
    return files


def load_manifest(path):
    """Return {path: sha256} from a manifest file, or stop with one line when it is not a manifest 'record' wrote."""
    try:
        return parse_manifest(read_text(path))
    except (InvalidLock, UnicodeDecodeError):
        stop(f"{path} is not a manifest written by 'record'")


def load_lock(spec_dir):
    """Return the tests lock of a spec folder, empty when it has none; stop when the file is not a lock."""
    path = lock_path(spec_dir)
    if not records_looked.there(path):
        return {"tasks": {}, "changes": []}
    try:
        return parse_lock(read_text(path))
    except (InvalidLock, UnicodeDecodeError):
        stop(f"{path} is not a tests lock written by 'lock'")


def locked_files(data):
    """Return {file: sha256} over every task in the lock."""
    files = {}
    for task in data["tasks"].values():
        files.update(task["files"])
    return files


def approver(name):
    """Say whether a name is an allowed approver: a reviewing agent kind or 'person:<name>', never a code writer."""
    text = unicodedata.normalize("NFKC", name).strip().lower()
    if text.startswith("person:"):
        who = re.sub(r"[^a-z0-9]", "", text[len("person:"):])
        for role in (who, who[3:] if who.startswith("the") else who):
            if role.removesuffix("agent") in CODE_WRITERS:
                return False
        return bool(who)
    return re.sub(r"[^a-z0-9]", "", text.rsplit(":", 1)[-1]) in APPROVERS


def spec_key(folder):
    """Return the spec number (the NNN- prefix, as an int) of a folder name, or the whole name when it has none."""
    found = re.match(r"(\d+)-", folder)
    return int(found.group(1)) if found else folder


def names_a_person(name):
    """Say whether an --approved-by value names a person ('person:<name>'), read as approver() reads it."""
    return bool(name) and unicodedata.normalize("NFKC", name).strip().lower().startswith("person:")


def item_of(spec_dir):
    """Return the item of a spec folder, None for a single run; stop when it is not a valid one.

    In a layout-2 split of kind project the feature's folder name is its id (no item.json is read); a single split's
    features are single runs.
    """
    feature = feature_of(spec_dir)
    if feature is not None:
        try:
            kind = loop_paths.split_kind(split_of(spec_dir))
        except loop_paths.NotSet as error:
            stop(str(error))
        return {"item": feature, "feature": feature} if kind == "project" else None
    try:
        return loop_paths.read_item(spec_dir)
    except loop_paths.NotSet as error:
        stop(str(error))


def project_dir_of(spec_dir):
    """Return the folder holding the project lock: layout 1 the 'project' folder beside the spec, layout 2 the split."""
    split = split_of(spec_dir)
    if split is not None:
        if split == os.path.abspath(spec_dir):
            stop(f"{spec_dir} is a split, not a feature folder")
        return split
    return os.path.join(os.path.dirname(os.path.abspath(spec_dir)), PROJECT)


def spec_names(project_dir):
    """Return the names of the folders whose own lock a project lock may take corrections from, in order.

    Layout 1: the numbered spec folders beside project/. Layout 2: the folders of the split itself (features and
    repair items); another split's are never read.
    """
    if split_of(project_dir):
        names = sorted(name for name in os.listdir(project_dir) if not name.startswith(".")
                       and os.path.isdir(os.path.join(project_dir, name)) and name not in loop_paths.RESERVED)
        bad = [name for name in names if os.path.islink(os.path.join(project_dir, name))
               or not (loop_paths.FEATURE_NAME.match(name) or REPAIR_NAME.match(name))]
        if bad:
            stop(f"{project_dir} holds {', '.join(bad)}: neither a feature name nor repair-N, so it is not read")
        return names
    return [name for _, name in loop_paths.numbered(os.path.dirname(os.path.abspath(project_dir)))]
