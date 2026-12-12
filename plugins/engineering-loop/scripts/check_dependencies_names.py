"""Names, limits and kinds of dependency manifests, with the two errors the checker raises."""
import fnmatch
import hashlib
import json
import os
import posixpath
import re
from functools import lru_cache

MAX_MANIFEST_BYTES = 1_000_000
MAX_MANIFESTS_PER_RUN = 200
MAX_TOTAL_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 64
MAX_NAME_CHARS = 1024
MAX_LINE_CHARS = 8192
MAX_TOML_DEPTH = 128
MANIFEST_NAMES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dependency_manifests.json")


class CannotCheck(Exception):
    """A manifest cannot be parsed or read safely enough to know its dependency set."""


class NotChecked(Exception):
    """A manifest or dependency section was not read, so no dependency set is claimed."""


REQUIREMENTS_NAME = re.compile(r"(?:.*requirements.*|constraints.*)\.(?:txt|in)")


def manifest_kind(path):
    """Return the manifest format of a path, or None when it is not a dependency manifest the checker reads."""
    parts = path.casefold().split("/")
    name = parts[-1]
    if name == "package.json":
        return "package.json"
    if name in ("pyproject.toml", "go.mod", "cargo.toml"):
        return name
    if REQUIREMENTS_NAME.fullmatch(name) or (name.endswith((".txt", ".in")) and "requirements" in parts[:-1]):
        return "requirements"
    return None


@lru_cache(maxsize=1)
def unread_manifest_patterns():
    """Return the (names, globs) of dependency manifests the checker knows but does not read, from the data file."""
    with open(MANIFEST_NAMES_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return frozenset(name.casefold() for name in data["names"]), tuple(name.casefold() for name in data["globs"])


@lru_cache(maxsize=1)
def lockfile_names():
    """Return the lockfile base names, lower case, from the data file: they pin versions, never name a package."""
    with open(MANIFEST_NAMES_FILE, encoding="utf-8") as handle:
        return frozenset(name.casefold() for name in json.load(handle)["lockfiles"])


def is_lockfile(path):
    """Return whether a path is a lockfile the data file lists, or a *.lock file."""
    name = posixpath.basename(path).casefold()
    return name in lockfile_names() or name.endswith(".lock")


def unparsed_manifest_reason(path):
    """Return the non-blocking reason for a manifest-looking file, or None."""
    name = posixpath.basename(path).casefold()
    names, globs = unread_manifest_patterns()
    if name in names or any(fnmatch.fnmatchcase(name, pattern) for pattern in globs):
        return "not a supported format"
    return None


def shown(value, limit=80):
    """Return a value on one line, cut at LIMIT with a '…' and a hash of the whole, so a cut hides no change."""
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…#{hashlib.sha256(text.encode()).hexdigest()[:6]}"


def note_section(notes, path, what):
    """Record one file-scoped section the checker did not read."""
    if notes is None:
        raise CannotCheck(f"{path}: {what}")
    notes.append(f"{path}: {what}")
