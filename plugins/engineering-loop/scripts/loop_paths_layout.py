"""Say how a specs folder is laid out: spec numbers, splits, features and the item record."""
import hashlib
import json
import os
import re
import records_looked
from loop_paths_files import NotSet


SPEC_FOLDER = re.compile(r"^(\d+)-")

ITEM = "item.json"

# \Z, not $: "$" also matches before a trailing newline, so "W1\n" would pass these three
ITEM_ID = re.compile(r"^[WR]\d+\Z")

PROJECT_BRANCH = re.compile(r"^project/[a-z0-9]+(-[a-z0-9]+)*\Z")

APPROVAL = re.compile(r"^[0-9a-f]{64}\Z")

LAYOUT, LAYOUT_LINE = ".layout", "specs-layout: 2"

SPLIT_FILE, FEATURE_FILE, APPROVAL_FILE = "split.md", "feature.md", "approval.json"

SPLIT_NAME = re.compile(r"^(?=.{1,40}\Z)[a-z0-9]+(-[a-z0-9]+)*\Z")

SPLIT_KIND = re.compile(r"^kind:[ \t]*(project|single)[ \t]*$", re.MULTILINE)

RESERVED = frozenset({"checks", "design", "ref", "project", "features", "shared", "con", "prn", "aux", "nul",
                      *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))})


def parse_item(text, label):
    """Return the item.json in a text as a dict; raise NotSet, naming label, when it is not one."""
    try:
        item = json.loads(text)
    except ValueError as error:
        raise NotSet(f"cannot read {label}: {error}") from error
    shaped = isinstance(item, dict) and set(item) == {"item", "base", "approval"}
    if not shaped or not all(isinstance(value, str) for value in item.values()):
        raise NotSet(f"{label} must hold exactly item, base and approval, each a string")
    named = ((ITEM_ID, "item"), (PROJECT_BRANCH, "base"), (APPROVAL, "approval"))
    if not all(pattern.match(item[key]) for pattern, key in named):
        raise NotSet(f"{label} names an item like W012, a base like project/[slug] and a sha256 approval")
    return item


def read_item(folder):
    """Return the spec folder's item.json as a dict, None when it has none; a malformed one raises NotSet."""
    path = os.path.join(folder, ITEM) if folder else ""
    if not path or not records_looked.there(path):
        return None
    try:
        with records_looked.text(path) as handle:
            return parse_item(handle.read(), path)
    except (OSError, ValueError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error


def approval_hash(paths):
    """Return the sha256 of the project folder's project/approval.json, or None when it is not there."""
    try:
        with records_looked.raw(os.path.join(paths["folder"], "project", "approval.json")) as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def numbered(folder):
    """Return (spec number, folder name) for every spec folder in the project folder, duplicates included."""
    if not os.path.isdir(folder):
        return []
    names = sorted(name for name in os.listdir(folder) if os.path.isdir(os.path.join(folder, name)))
    return [(int(SPEC_FOLDER.match(name).group(1)), name) for name in names if SPEC_FOLDER.match(name)]


def spec_folders(folder):
    """Return {spec number: folder name} for the specs in the project folder; two with one number is an error."""
    found = {}
    for number, name in numbered(folder):
        if number in found:
            raise NotSet(
                f"two spec folders in {folder} share the number {number:03d}: {found[number]} and {name}; "
                "give one of them another number"
            )
        found[number] = name
    return {SPEC_FOLDER.match(name).group(1): name for name in found.values()}


def spec_dir(paths, number):
    """Return the folder of the spec with this number, or None when there is none."""
    wanted = int(number)
    name = next((name for found, name in spec_folders(paths["folder"]).items() if int(found) == wanted), None)
    return os.path.join(paths["folder"], name) if name else None


def valid_split_name(name):
    """Say whether a name may be a new split: the split grammar, not reserved, and not a layout-1 spec folder's."""
    return bool(SPLIT_NAME.match(name)) and not reserved_name(name) and not SPEC_FOLDER.match(name)


def reserved_name(name):
    """Say whether a split or feature name is one the layout keeps for itself (a folder it uses, or a device name)."""
    return name in RESERVED or name.startswith("repair-")


def layout_of(folder):
    """Return 2 for a project folder with the layout marker, 1 for one with a project/ or NNN-* folder, else None.

    A folder with the marker and a layout-1 folder too is mixed: it raises NotSet, never a guess.
    """
    marker = os.path.join(folder, LAYOUT)
    try:
        with open(marker, encoding="utf-8-sig") as handle:  # a BOM (some Windows editors) is no part of the text
            text = handle.read().strip()
    except FileNotFoundError:
        text = None
    except OSError as error:
        raise NotSet(f"cannot read {marker}: {error.strerror}") from error
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    legacy = any(os.path.isdir(os.path.join(folder, name)) and (name == "project" or SPEC_FOLDER.match(name))
                 and not os.path.isfile(os.path.join(folder, name, SPLIT_FILE)) for name in names)
    if text is None:
        return 1 if legacy else None
    if text != LAYOUT_LINE:
        raise NotSet(f"{marker} says {text!r}; this loop reads only {LAYOUT_LINE!r}")
    if legacy:
        raise NotSet(f"{folder} has the layout-2 marker and also a project/ or NNN-* folder (layout 1); "
                     "it is a mixed folder and nothing guesses which layout is meant")
    return 2


def child_dirs(folder, marker):
    """Return {name: path} for the real direct child folders of folder that hold a file named marker."""
    if not os.path.isdir(folder):
        return {}
    found = {}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.startswith(".") and os.path.isdir(path) and not os.path.islink(path) \
                and os.path.isfile(os.path.join(path, marker)):
            found[name] = path
    return found


def split_dirs(paths):
    """Return {split name: folder} for every direct child of the project folder that holds split.md."""
    return child_dirs(paths["folder"], SPLIT_FILE)


def feature_dirs(paths):
    """Return [(feature name, split name, folder)] for every folder with a feature.md in a split, duplicates too."""
    return [(name, split, path) for split, folder in split_dirs(paths).items()
            for name, path in child_dirs(folder, FEATURE_FILE).items()]


def split_kind(folder):
    """Return 'project' or 'single', the kind split.md in this split folder names; anything else raises NotSet."""
    path = os.path.join(folder, SPLIT_FILE)
    try:
        with open(path, encoding="utf-8-sig") as handle:
            found = SPLIT_KIND.search(handle.read())
    except OSError as error:
        raise NotSet(f"cannot read {path}: {error.strerror}") from error
    if not found:
        raise NotSet(f"{path} must hold a line 'kind: project' or 'kind: single'")
    return found.group(1)


def run_key(paths, split):
    """Return the one name the driver's lock, hash record, session folder and stop file of a split are filed under."""
    if not SPLIT_NAME.match(split):
        raise NotSet(f"{split!r} is not a split name (lowercase letters, digits and single hyphens)")
    tag = hashlib.sha256(os.path.join(paths["folder"], split).encode("utf-8")).hexdigest()[:10]
    return f"{paths['project']}-{split}-{tag}"


def approved_content(path):
    """Return the sha256 of the files map in an approval.json (what was approved, not who or when); None if missing."""
    try:
        with records_looked.text(path) as handle:
            approval = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error
    files = approval.get("files") if isinstance(approval, dict) else None
    if not isinstance(files, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                              and APPROVAL.match(value) for key, value in files.items()):
        raise NotSet(f"{path} holds no files map of file names to sha256 hashes")
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
