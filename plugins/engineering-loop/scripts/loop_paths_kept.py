"""Answers git need not be asked for twice: a repo question outside every repo, and a config parsed once."""
import functools
import os
import subprocess

import interpreter


NEEDS_A_REPO = ("--show-toplevel", "--absolute-git-dir", "--git-dir", "--git-common-dir", "--abbrev-ref")
PLACE_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_CEILING", "GIT_COMMON_DIR", "GIT_OBJECT", "GIT_NAMESPACE")


def outside_a_repo(folder, args):
    """Return git's own failure for a repo question asked in a folder with no repo in it or above it, else None.

    Only for rev-parse with a repo flag and for symbolic-ref, which fail there, and only when git is on the PATH (a
    missing git stays the failure it is). Any .git entry (a folder, or the file of a worktree or submodule), any
    bare-looking folder (HEAD and objects) or any variable that moves git's places means a repo may be there, so git is
    asked as before. A process start is what a Windows runner spends its seconds on, and a hook call in a folder
    outside every repo cost four of them."""
    word = args[0] if args else ""
    asks = word == "symbolic-ref" or word == "rev-parse" and any(arg in NEEDS_A_REPO for arg in args)
    if not asks or not os.path.isdir(folder) or any(name.startswith(PLACE_VARIABLES) for name in os.environ) \
            or not interpreter.present("git"):
        return None
    top = os.path.realpath(folder)
    while True:
        if os.path.lexists(os.path.join(top, ".git")) or all(os.path.exists(os.path.join(top, name))
                                                             for name in ("HEAD", "objects")):
            return None
        if top == os.path.dirname(top):
            break
        top = os.path.dirname(top)
    return subprocess.CompletedProcess(list(args), 128, "", "fatal: not a git repository (or any of the parent "
                                                            "directories): .git\n")


def kept_by_bytes(parse, limit=256):
    """Return parse(data, name) with its answer kept for the process by the bytes: a changed file is parsed afresh.

    Every git call in a specs repo checks its config files, and each check was a process start; a list answer is
    handed out as a copy, so no caller changes what the next one gets."""
    kept = {}

    @functools.wraps(parse)
    def wrapper(data, name="config"):
        """Return the kept answer for these bytes, or parse them and keep it."""
        if data not in kept:
            if len(kept) >= limit:
                kept.clear()
            found = parse(data, name)
            kept[data] = None if found is None else tuple(found)
        return None if kept[data] is None else list(kept[data])

    wrapper.kept = kept
    return wrapper
