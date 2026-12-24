"""Find a new .gitattributes mark that has git show source files as binary, for check_tool_configs.py."""
import fnmatch
import posixpath
import re

from check_tool_configs_git import INDEX, blob_at, bytes_at_head
from loop_git_text import SOURCE
from loop_md import git, untracked

NAME = ".gitattributes"
HIDING = {"-diff", "binary"}
GENERATED = ("*.min.*", "*.map", "*.lock", "*-lock.*", "*.generated.*", "*.snap")  # nobody reads these as source
LINE = re.compile(r'\s*("(?:\\.|[^"\\])*"|[^\s#]\S*)(.*)')
WILD = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}


def marks(data):
    """Return the patterns a .gitattributes text marks as not to be shown, its own macros followed."""
    macros, found = set(HIDING), []
    for line in (data or b"").decode("utf-8", "surrogateescape").lstrip("\ufeff").splitlines():
        match = LINE.match(line)
        if not match:
            continue
        pattern, words = match[1], set(match[2].split())
        if pattern.startswith("[attr]"):
            if words & macros:
                macros.add(pattern[len("[attr]"):])
        elif words & macros:
            found.append(pattern[1:-1] if pattern.startswith('"') else pattern)
    return found


def matcher(pattern):
    """Return a test of a path, relative to the attributes file's folder, against one attributes pattern."""
    parts = re.split(r"(\*\*/|\*\*|\*|\?|\[[^]/]+\])", pattern.lstrip("/"))
    body = "".join(WILD.get(part) or (part.replace("[!", "[^") if part.startswith("[") and part.endswith("]")
                                      else re.escape(part)) for part in parts)
    anywhere = "" if "/" in pattern else "(?:.*/)?"
    return re.compile(anywhere + body, re.IGNORECASE | re.DOTALL).fullmatch


def source(path):
    """Say whether a path is source a person reads: a source suffix, and not a generated or lock file."""
    name = posixpath.basename(path).lower()
    return name.endswith(SOURCE) and not any(fnmatch.fnmatchcase(name, pattern) for pattern in GENERATED)


def paths_of(repo, head):
    """Return the files a mark could apply to: those of the head commit, else the index's and the untracked."""
    if head and head != INDEX:
        return git(repo, "ls-tree", "-r", "-z", "--name-only", "--end-of-options", head)
    return git(repo, "ls-files", "-z") + ([] if head else untracked(repo))


def hidden_source(repo, base, head, files):
    """Return (attributes file, what it now hides) for each new mark that reaches a source file."""
    found, listed = [], None
    for status, old_path, path in files:
        if status == "D" or posixpath.basename(path) != NAME:
            continue
        folder = path[:-len(NAME)]
        before = None
        if status != "A" and old_path == path:
            before = blob_at(repo, base, old_path)
        added = [pattern for pattern in marks(bytes_at_head(repo, head, path)) if pattern not in marks(before)]
        for pattern in added:
            listed = paths_of(repo, head) if listed is None else listed
            test = matcher(pattern)
            hit = next((name for name in listed if name.startswith(folder) and source(name)
                        and test(name[len(folder):])), None)
            if hit or source(pattern):
                found.append((path, f"the new mark on {pattern!r} has git show source as binary ({hit or pattern})"))
    return found
