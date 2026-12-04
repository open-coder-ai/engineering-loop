"""Paths a git command is given, for the project branch rule: a file git writes inside a git folder can be a ref.

`git log --output=.git/refs/heads/project/x` writes a ref file, and `git init --template=<folder>` copies ref
files in. Every word of a git command is read as a path: one inside a git folder refuses the command, and so does
an output file the gate cannot place (a variable, a home folder, or a relative path when the State says not where).
"""
import os
import re

GIT_NAME = re.compile(r"^(?:\.git(?:[. ]*|:.*)|git~\d+)\Z", re.I)  # .git, and the names Windows reads as it
UNEXPANDED = re.compile(r"[$`]|^~")
OUTPUT = ("--output", "--output-directory")  # git takes any unique abbreviation
SHORT_OUTPUT = ("archive", "format-patch")  # the commands where -o names what is written
MESSAGE = re.compile(r"^(?:--message|-[A-Za-z]*m)\Z")


def within(path, folder):
    """Say whether a resolved path is the folder or inside it."""
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def inside(path, state, placed=True):
    """Say whether a path is inside a git folder: by a part named .git, or (placed) resolved from the command's
    folder into the repository's own git folders."""
    if any(GIT_NAME.match(part) for part in re.split(r"[\\/]+", path)):
        return True
    if state.where is None or not placed:
        return False
    try:
        full = os.path.realpath(os.path.join(state.where[0], path))
    except (OSError, ValueError):
        return True
    return any(within(full, folder) for folder in state.where[1:])


def outputs(word, args):
    """Return the values of a git command's output options (--output, --output-directory, -o where it names a
    file), and the file of a bundle create."""
    found = []
    for at, token in enumerate(args):
        name, equals, value = token.partition("=")
        if len(name) > 2 and any(option.startswith(name) for option in OUTPUT):
            found.append(value if equals else args[at + 1] if at + 1 < len(args) else "")
        elif word in SHORT_OUTPUT and token.startswith("-o") and not token.startswith("--"):
            found.append(token[2:] or (args[at + 1] if at + 1 < len(args) else ""))
    if word == "bundle":
        operands = [token for token in args if not token.startswith("-")]
        found += operands[1:2] if operands[:1] == ["create"] else []
    return found


def written(word, args, state):
    """Return how a git command names a path inside a git folder, or an output file the gate cannot place."""
    for value in outputs(word, args):
        if UNEXPANDED.search(value) or state.where is None and not os.path.isabs(value):
            return f"writes {value}, a file the gate cannot place"
        if inside(value, state):
            return f"writes {value}, inside a git folder, where a file can be a ref"
    here = state.where is not None and any(within(state.where[0], folder) for folder in state.where[1:])
    for at, token in enumerate(args):
        if at and MESSAGE.match(args[at - 1]) or token.startswith("--message="):
            continue  # a commit message, not a path
        path = token.partition("=")[2] if token.startswith("-") else token
        if path and inside(path, state, placed=not here):
            return f"names {path}, inside a git folder, where a file can be a ref"
    return None


def init_moves(found, names, state):
    """Return how a git init copies ref files into a repository: a template, given or stored; else None.

    A stored init.templateDir passes only for a folder that is new or empty. GIT_TEMPLATE_DIR and the system's
    own template folder are not read here.
    """
    if "template" in names:
        return "--template, which copies its files, ref files too, into the repository"
    if state.template == "":
        return None
    target = (found.operands + found.paths + ["."])[0]
    if state.where is not None:
        full = os.path.realpath(os.path.join(state.where[0], target))
        if not os.path.exists(full) or os.path.isdir(full) and not os.listdir(full):
            return None
    return "with init.templateDir stored or unread, which copies its files, ref files too, into the repository"
