"""Check an installed plugin's files against its own hash list (files.sha256) and name a mismatch in one line."""
import argparse
import hashlib
import json
import os
import re
import sys

from loop_md import console_replace

LIST = "files.sha256"
SKIP = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}  # folders a tool leaves
STRAY = {".DS_Store", "Thumbs.db", "desktop.ini"}  # files a file manager leaves
NAMED = 3  # file names a mismatch line gives


def numbers(version):
    """Return a version's three dotted numbers as a tuple that compares; ValueError when it is not x.y.z."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"the version {version!r} is not three dotted numbers (x.y.z): 0.3.0-rc.1 sorts below 0.3.0")
    return tuple(int(part) for part in version.split("."))


def digest_bytes(data):
    """Return the sha256 of file content, a CRLF read as LF so a Windows checkout hashes as the source."""
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def digest(path):
    """Return the sha256 of a file (see digest_bytes)."""
    with open(path, "rb") as handle:
        return digest_bytes(handle.read())


def listing(plugin_dir):
    """Return {path relative to the plugin, with /: sha256} of every file in it except the list and bytecode."""
    found = {}
    for top, folders, files in os.walk(plugin_dir):
        folders[:] = sorted(name for name in folders if name not in SKIP)
        for name in files:
            path = os.path.join(top, name)
            rel = os.path.relpath(path, plugin_dir).replace(os.sep, "/")
            if rel != LIST and name not in STRAY and not name.endswith(".pyc") and not os.path.islink(path):
                found[rel] = digest(path)
    return found


def hash_text(plugin_dir, generated=None):
    """Return the text of the hash list: one `sha256  path` line per file, sorted by path. `generated` is {repo path:
    text} of files not yet written as they will be, so the list can be made before them."""
    found, prefix = listing(plugin_dir), "plugins/engineering-loop/"
    for path, text in (generated or {}).items():
        if path.startswith(prefix) and path[len(prefix):] != LIST:
            found[path[len(prefix):]] = digest_bytes(text.encode("utf-8"))
    return "".join(f"{value}  {rel}\n" for rel, value in sorted(found.items()))


def kept(plugin_dir):
    """Return {path: sha256} from the plugin's own list, or None when it has none or cannot be read."""
    try:
        with open(os.path.join(plugin_dir, LIST), encoding="utf-8") as handle:
            rows = [line.split("  ", 1) for line in handle.read().splitlines() if line.strip()]
        return {rel: value for value, rel in rows}
    except (OSError, ValueError):
        return None


def version(plugin_dir):
    """Return the version in the plugin's plugin.json, or 'unknown'."""
    try:
        with open(os.path.join(plugin_dir, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
            found = json.load(handle).get("version")
    except (OSError, ValueError, AttributeError):
        return "unknown"
    return found if isinstance(found, str) and len(found) <= 64 else "unknown"


def names(items):
    """Return up to NAMED file names, then how many more."""
    items = sorted(items)
    return ", ".join(items[:NAMED]) + (f" and {len(items) - NAMED} more" if len(items) > NAMED else "")


def check(plugin_dir):
    """Return (exit code, the one line): 0 when every file matches the list, 1 on a mismatch, 2 when unmeasured."""
    expected = kept(plugin_dir)
    if not expected:
        return 2, f"plugin skew: unmeasured ({LIST} is missing or empty in {os.path.basename(plugin_dir)})"
    actual = listing(plugin_dir)
    changed = [rel for rel in actual if rel in expected and actual[rel] != expected[rel]]
    missing = [rel for rel in expected if rel not in actual]
    extra = [rel for rel in actual if rel not in expected]
    if not (changed or missing or extra):
        return 0, f"plugin skew: none (all {len(actual)} files of version {version(plugin_dir)} match {LIST})"
    parts = [f"{len(items)} {word} ({names(items)})" for word, items in
             (("changed", changed), ("missing", missing), ("extra", extra)) if items]
    return 1, (f"plugin skew: the installed plugin (version {version(plugin_dir)}) differs from its own {LIST}: "
               + ", ".join(parts) + "; it is not the source you read, so reinstall it before you trust a run")


def main(argv=None):
    """Print the one line for the plugin folder (default: this one) and exit with its code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        help="the plugin folder to check (default: the one this script is in)")
    code, line = check(parser.parse_args(argv).plugin_dir)
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
