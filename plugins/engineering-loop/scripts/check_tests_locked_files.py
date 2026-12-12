"""File reads, digests and error types of check_tests_locked.py (H5 split, moved unchanged)."""
import hashlib
import os
import stat
from loop_md import git, is_build_output, tracked_at, untracked

def present(repo, name):
    """Say whether anything, a link included, is at a path of the working tree."""
    return os.path.lexists(os.path.join(repo, name))


def regular_in_tree(repo, name):
    """Say whether a path is a regular file in the working tree, with no symbolic link along the way."""
    parts = name.split("/")
    try:
        for count in range(1, len(parts) + 1):
            info = os.lstat(os.path.join(repo, *parts[:count]))
            if stat.S_ISLNK(info.st_mode) or (count < len(parts) and not stat.S_ISDIR(info.st_mode)):
                return False
        return stat.S_ISREG(info.st_mode)
    except OSError:
        return False


def raw_digest(repo, name):
    """Return the sha256 of a file's bytes as they are on disk, or None when it cannot be read."""
    try:
        with open(os.path.join(repo, name), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def handed_over(repo):
    """Return (files changed or added in the working tree since HEAD, build-output files left out)."""
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files.update(untracked(repo, build_output=True))
    held = tracked_at(repo)
    kept = {name for name in files if not is_build_output(name, tracked=held)}
    return sorted(kept), len(files) - len(kept)


def refuse_build_output(names, where, repo=None):
    """Refuse files named explicitly that are build output; return the exit code, or None when none is.

    A path is tracked only when a commit says so: in a repo with no commit yet a staged build/ file is still build
    output.
    """
    held = tracked_at(repo, committed=True) if repo else ()
    found = [name for name in names if is_build_output(name, tracked=held)]
    if not found:
        return None
    print(f"tests locked: REFUSED ({len(found)} file(s) named in {where} are build output, never test files)")
    for name in found:
        print(f"- {name}")
    return 1


class HistoryUnreadable(Exception):
    """The specs history could not be read in full: out of time, a blob over 2 MB, too much data, or git failed."""


class UnreadableLock(Exception):
    """A tests lock is committed but is not one 'lock' writes, or git could not say whether one is."""


class GitFailed(UnreadableLock):
    """Git failed while reading a committed tests lock, so whether there is one is not known."""
