"""Gate layout 2: the state files of a project, split and feature, and the lock check (H5b split)."""
import hashlib
import json
import os
import tempfile

import loop_paths

from gate_layout2_base import STATE, FEATURE_STATE, SPLIT_SETTINGS, OTHER_FILES, same, inside


def is_layout2(project):
    """Say whether a project folder of a specs repo carries the layout-2 marker."""
    return os.path.isfile(os.path.join(project, loop_paths.LAYOUT))


def parts_of(path, project):
    """Return the folders and file a path is below the project folder (casefolded), or None when it is not below it."""
    relative = os.path.relpath(path, project)
    return None if relative == "." or relative == ".." or relative.startswith(".." + os.sep) \
        else [part.casefold() for part in relative.split(os.sep)]


def state_file(path, project, name=None):
    """Say whether a path is one of the loop's own state files in a layout-2 project: the status, approval and tests
    lock files of a split, the item.json, approval.json and tests-lock.json of a feature, its .run/run-log.jsonl.

    Any folder under the project folder counts as a split, and any folder in it as a feature, so a split or feature
    that is not there yet is guarded too.
    """
    parts = parts_of(path, project) if is_layout2(project) else None
    if not parts:
        return False
    name = (name or parts[-1]).casefold()
    if len(parts) == 2:
        return name in STATE
    if len(parts) == 3:
        return name in (*STATE, *FEATURE_STATE)
    return len(parts) == 4 and parts[2] == ".run" and name == "run-log.jsonl"


def split_settings(path, project):
    """Say whether a path is a split's engineering-loop.md: its budget and stop lines, not changed during a run."""
    parts = parts_of(path, project) if is_layout2(project) else None
    return bool(parts) and len(parts) == 2 and parts[1] == SPLIT_SETTINGS


def names_of_project(project):
    """Return ({feature name: [paths]}, [split names]) of a layout-2 project folder, casefolded."""
    paths = {"folder": project}
    try:
        features = loop_paths.feature_dirs(paths)
        splits = list(loop_paths.split_dirs(paths))
    except OSError:
        return {}, []
    found = {}
    for name, _, folder in features:
        found.setdefault(name.casefold(), []).append(folder)
    return found, [split.casefold() for split in splits]


def name_in_use(path, project):
    """Return the refusal for a write that makes a folder named like a feature or a split of the project that is in
    another place: one name, one folder, over every split. A folder that is there already is not made again."""
    parts = parts_of(path, project) if is_layout2(project) else None
    if not parts or parts[0].startswith("."):
        return []
    features, splits = names_of_project(project)
    real = os.path.relpath(path, project).split(os.sep)
    for depth in (0, 1):
        if len(parts) <= depth or os.path.lexists(os.path.join(project, *real[:depth + 1])):
            continue
        name, held = parts[depth], features.get(parts[depth], [])
        if name in splits or held:
            where = os.path.join(project, *real[:depth]).rstrip(os.sep)
            place = os.path.relpath(where, project) if depth else "the project"
            other = held[0] if held else "a split"
            return [f"specs repo: {name} is a new folder in {place}, but {name} is already the name of {other}: one "
                    "name, one folder, over every split. Use another name."]
    return []


def own_folder(path, project, run, how):
    """Return the refusal for a write by a feature session, in a layout-2 project, outside its own feature folder."""
    if not run or not is_layout2(project) or not inside(path, project) or inside(path, run):
        return []
    mine = os.path.basename(run.rstrip(os.sep))
    parts = parts_of(path, project)
    if parts and len(parts) >= 3 and os.path.isfile(os.path.join(project, *os.path.relpath(path, project).split(
            os.sep)[:2], loop_paths.FEATURE_FILE)):
        return [f"specs repo: feature {mine} may not change feature {parts[1]} ({how})."]
    relative = os.path.relpath(path, project).replace(os.sep, "/")
    if "$" in relative or "`" in relative:
        return [f"specs repo: cannot tell whether {relative} is inside this run's folder "
                f"{os.path.relpath(run, project)}/: the command does not settle that variable or substitution. "
                f"Write the path out ({how})."]
    return [f"specs repo: {relative} is outside this run's folder {os.path.relpath(run, project)}/: a feature "
            f"session changes only its own feature folder ({how})."]


def state_names(project):
    """Return the paths of the state files and every feature's own files in a layout-2 project folder."""
    found = []
    try:
        for _, folder in loop_paths.split_dirs({"folder": project}).items():
            found += [os.path.join(folder, name) for name in (*STATE, SPLIT_SETTINGS)]
        for _, _, folder in loop_paths.feature_dirs({"folder": project}):
            found += [os.path.join(folder, name) for name in (*FEATURE_STATE, *OTHER_FILES)]
            found.append(os.path.join(folder, ".run", "run-log.jsonl"))
    except OSError:
        pass
    return found


def split_names(project):
    """Return the names of the folders in a layout-2 project folder that a split may be: every folder not hidden, so a
    split the gate has not read (no split.md yet) still says the project has a run. Empty for another layout."""
    if not is_layout2(project):
        return []
    try:
        return sorted(name for name in os.listdir(project)
                      if not name.startswith(".") and os.path.isdir(os.path.join(project, name)))
    except OSError:
        return []


def project_files(project):
    """Return the approval.json and status.json of each split of a layout-2 project folder: they say a repo has a
    project, as project/approval.json and project/status.json do in layout 1."""
    return [os.path.join(project, split, name) for split in split_names(project)
            for name in ("approval.json", "status.json")]


def split_records(project, home):
    """Return the paths of each split's hash record and driver lock in the loop's home, filed as loop_paths.run_key
    names them (the key the driver uses); a folder that is no valid split name is keyed the same way by hand."""
    found = []
    for split in split_names(project):
        paths = {"folder": project, "project": os.path.basename(project)}
        try:
            key = loop_paths.run_key(paths, split)
        except loop_paths.NotSet:
            tag = hashlib.sha256(os.path.join(project, split).encode("utf-8")).hexdigest()[:10]
            key = f"{paths['project']}-{split}-{tag}"
        start = os.path.join(home, "project-run", key)
        found += [start + ".state.json", start + ".lock"]
    return found


ITEM_KEYS = {"feature", "base", "split_content", "feature_content"}


def parse_item(text, label, folder):
    """Return a layout-2 item.json as a dict; raise loop_paths.NotSet when it is not one for the feature folder.

    Exactly feature, base, split_content and feature_content, each a string: the feature is the folder's own name, the
    base is project/[split] of the split the folder sits in, and both contents are sha256 hashes.
    """
    try:
        item = json.loads(text)
    except ValueError as error:
        raise loop_paths.NotSet(f"cannot read {label}: {error}") from error
    shaped = isinstance(item, dict) and set(item) == ITEM_KEYS
    if not shaped or not all(isinstance(value, str) for value in item.values()):
        raise loop_paths.NotSet(f"{label} must hold exactly feature, base, split_content and feature_content, "
                                "each a string")
    folder = os.path.abspath(folder)
    if item["feature"] != os.path.basename(folder) \
            or item["base"] != "project/" + os.path.basename(os.path.dirname(folder)) \
            or not loop_paths.PROJECT_BRANCH.match(item["base"]) \
            or not all(loop_paths.APPROVAL.match(item[key]) for key in ("split_content", "feature_content")):
        raise loop_paths.NotSet(f"{label} must name its own feature folder ({os.path.basename(folder)}), the base "
                                f"project/{os.path.basename(os.path.dirname(folder))} of its split, and sha256 hashes")
    return item


def content_of(raw):
    """Return the approved content (loop_paths.approved_content) of an approval.json given as bytes, else None."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "approval.json")
        with open(path, "wb") as handle:
            handle.write(raw)
        try:
            return loop_paths.approved_content(path)
        except loop_paths.NotSet:
            return None


def lock_untouched(split, specs):
    """Say whether a split has never had a tests lock and has no feature merged: then the project lock rule has
    nothing to judge. A lock that was committed once, or a status.json that cannot be read, says no."""
    if os.path.lexists(os.path.join(split, "tests-lock.json")):
        return False
    try:
        done = loop_paths.run_in(specs, ["log", "-1", "--all", "--format=%H", "--",
                                         os.path.relpath(os.path.join(split, "tests-lock.json"), specs)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                                 timeout=60)
    except loop_paths.NotSet:  # a specs repo whose config or hooks are refused cannot be read: not untouched
        return False
    if done.returncode != 0 or done.stdout.strip():
        return False
    try:
        with open(os.path.join(split, "status.json"), encoding="utf-8") as handle:
            items = json.load(handle).get("items", {})
        return not any(isinstance(item, dict) and item.get("state") == "merged" for item in items.values())
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError):
        return False


def loop_names(paths):
    """Return (the project's folder name, its split names, its feature names) of a layout-2 project, for loop_file."""
    features, splits = names_of_project(paths["folder"])
    return (paths["project"],), tuple(sorted(splits)), tuple(sorted(features))
