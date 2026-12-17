"""Check 6, commands that name a test folder the backlog says a feature will make: not run, not failed.

After approval check 6 runs the split's commands in a fresh clone. A command such as `pytest tests/invariants` names a
folder that does not exist yet when the backlog has a feature make it, so it would exit 4 (pytest: file or directory
not found) and a fix would need a new approval. A path that the backlog does not name stays a failure, and so does a
command whose paths all exist.
"""
import os
import re

import toolchain

PYTEST_EMPTY = re.compile(r"no tests ran|collected 0 items", re.IGNORECASE)
ITEM = re.compile(r"^###\s+(W\d+)\b", re.MULTILINE)
SHELL = re.compile(r"[$*?{}()<>|&;`\\\"'=\[\]:~]")


def paths_of(command):
    """Return the relative paths a command names (words with a slash, no option, no shell syntax), in order."""
    found = []
    for word in command.split()[1:]:  # the first word is the program, which may be a path (.venv/bin/python)
        word = word.split("::", 1)[0]
        if word.startswith(("-", "/")) or SHELL.search(word) or "/" not in word:
            continue
        if ".." in word.split("/") or word in found:
            continue
        found.append(word)
    return found


def read_backlog(ctx):
    """Return the text of the split's backlog.md, or "" when it cannot be read."""
    try:
        with open(os.path.join(ctx.get("folder") or "", "backlog.md"), encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError):
        return ""


def named_by(backlog, path):
    """Return the ID of the backlog item whose text first names `path`, a file inside it, or a folder around it (two
    or more segments: `tests` alone names nothing), else ""."""
    wanted = path.removeprefix("./").rstrip("/")
    parts = wanted.split("/")
    names = [wanted] + ["/".join(parts[:count]) for count in range(len(parts) - 1, 1, -1)]
    starts = [found.start() for name in names if name for found in
              [re.search(r"(?<![\w./-])" + re.escape(name) + r"(?![\w.-])", backlog)] if found]
    if not starts:
        return ""
    heads = ITEM.findall(backlog[:min(starts)])
    return heads[-1] if heads else "the backlog"


def waits(ctx, command, tree, code=None, output=""):
    """Return why `command` is not run yet, or "" when it must run (before it: code is None) or fail (after it).

    Before the run: every path it names that the clone lacks is named by the backlog. After the run: pytest ran
    nothing (exit 5) in folders that all exist and are all named by the backlog.
    """
    paths = paths_of(command)
    if code is not None:
        if code != 5 or not PYTEST_EMPTY.search(output or ""):
            return ""
        absent, paths = [], [path for path in paths if os.path.exists(os.path.join(tree, path))]
    else:
        absent = [path for path in paths if not os.path.exists(os.path.join(tree, path))]
        paths = absent
    backlog = read_backlog(ctx)
    items = {path: named_by(backlog, path) for path in paths}
    if not paths or not all(items.values()):
        return ""
    verb = "does not exist yet" if code is None else "holds no test yet"
    return "; ".join(f"{path} {verb} and backlog.md names it ({items[path]})" for path in paths)


def settle(text, root):
    """Return the check's line with a language whose tools are all on PATH said plainly, once its commands passed.

    toolchain says "not provisioned ... run npm ci" for every language the loop does not set up. On a pass the commands
    ran, so a language found on PATH is no fault; one that lacks a tool keeps its line.
    """
    try:
        found = toolchain.detect(root)
        table = toolchain.table()
    except toolchain.Unreadable:
        return text
    for line in toolchain.other_lines(root, found):
        language = line.split(":", 1)[0]
        if not toolchain.missing(table[language], root):
            text = text.replace(line, f"{language}: on PATH; the loop does not install it, and the commands passed")
    return text
