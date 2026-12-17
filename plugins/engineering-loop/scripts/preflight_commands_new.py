"""Check 6, commands that name a test folder the backlog says a feature will make: not run, not failed.

After approval check 6 runs the split's commands in a fresh clone. A command such as `pytest tests/invariants` names a
folder that does not exist yet when the backlog has a feature make it, so it would exit 4 (pytest: file or directory
not found) and a fix would need a new approval. A command is not run only when it is one plain command, every path
it names is absent from the clone, and an item of backlog.md names each one as something to make. When in doubt it
runs, and fails as before: an unnamed path, a path that exists, a compound command, a folder that exists and ran
no test.
"""
import os
import re

import toolchain

ITEM = re.compile(r"^###\s+(W\d+)\b.*$", re.MULTILINE)
SHELL = re.compile(r"[$*?{}()<>|&;`\\\"'=\[\]:~!#\n]")
OPERATOR = re.compile(r"&&|\|\||[;|&`\n<>]|\$\(")
NEGATED = re.compile(r"\b(?:not|never|no|none|without|out of scope|else|elsewhere|instead|leaves?|left|later|remov\w+|"
                     r"delet\w+|drop\w*|exclud\w+|skip\w*)\b|n't", re.IGNORECASE)


def words_of(command):
    """Return the words after the program word that are not options (the first word may be a path: .venv/bin/python)."""
    return [word.split("::", 1)[0] for word in command.split()[1:] if not word.startswith("-")]


def read_backlog(ctx):
    """Return the text of the split's backlog.md, or "" when it cannot be read."""
    try:
        with open(os.path.join(ctx.get("folder") or "", "backlog.md"), encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError):
        return ""


def items_of(backlog):
    """Return [(item ID, its lines)]: only text under a `### W` heading counts, never what comes before the first."""
    heads = list(ITEM.finditer(backlog))
    return [(head.group(1), backlog[head.start():heads[i + 1].start() if i + 1 < len(heads) else len(backlog)]
             .splitlines()) for i, head in enumerate(heads)]


def named_by(backlog, path, tree=None):
    """Return the ID of the item that names `path` as something to make, else "".

    Named: the path, a file inside it, or (when `tree` is given) a folder of two or more segments around it that the
    clone lacks too. A line that says no, never, not or out of scope names nothing; neither does text outside an item.
    """
    wanted = path.removeprefix("./").rstrip("/")
    parts = wanted.split("/")
    names = [wanted] + [around for around in ("/".join(parts[:count]) for count in range(len(parts) - 1, 1, -1))
                        if tree is not None and not os.path.exists(os.path.join(tree, around))]
    patterns = [re.compile(r"(?<![\w./-])" + re.escape(name) + r"(?![\w-])(?!\.\w)") for name in names if name]
    for item, lines in items_of(backlog):
        if any(pattern.search(line) and not NEGATED.search(line) for line in lines for pattern in patterns):
            return item
    return ""


def waits(ctx, command, tree):
    """Return why `command` is not run yet, or "" when it must run.

    Not run only when it is one plain command (no &&, ||, ;, |, &, newline, substitution or redirect), names a path,
    no word of it is a path that exists in the clone, and an item of the backlog names every absent path.
    """
    words = words_of(command)
    if OPERATOR.search(command) or any(SHELL.search(word) for word in words):
        return ""
    if any(os.path.exists(os.path.join(tree, word)) for word in words):
        return ""
    paths = [word for word in words if "/" in word and not word.startswith(("/", "..")) and ".." not in word.split("/")]
    paths = list(dict.fromkeys(paths))
    backlog = read_backlog(ctx)
    items = {path: named_by(backlog, path, tree) for path in paths}
    if not paths or not all(items.values()):
        return ""
    return "; ".join(f"{path} does not exist yet and backlog.md names it ({items[path]})" for path in paths)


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
