"""Read changed files and their bytes through the hardened git reads for check_tool_configs.py."""
import re
import subprocess

import check_dependencies
from check_dependencies import CannotCheck, NotChecked
from loop_md import GIT_SECONDS, git, missing_object, read, untracked

MAX_FILE_BYTES = 1_000_000
INDEX = ":index"  # as `head`: compare the index (what a commit would hold) instead of a commit or the work tree
BLOB = re.compile(r"100(?:644|664|755) blob ([0-9a-f]{40,64}) +(\d+)\t")


def changes(repo, base, head):
    """Return (status, old path, new path) for every file the task changed; a rename is one entry."""
    revisions = [base, head] if head and head != INDEX else [base]
    staged = ["--cached"] if head == INDEX else []
    tokens = git(repo, "diff", "--name-status", "-M", "-z", *staged, "--end-of-options", *revisions)
    found, index = [], 0
    while index < len(tokens):
        status = tokens[index][:1]
        width = 3 if status in "RC" else 2
        if index + width > len(tokens):
            raise CannotCheck("git diff --name-status output is cut short")
        found.append((status, tokens[index + 1], tokens[index + width - 1]))
        index += width
    if not head:  # a work-tree compare also sees the files git does not track yet
        found += [("A", path, path) for path in untracked(repo) if path not in {entry[2] for entry in found}]
    return found


def blob_at(repo, revision, path):
    """Return a file's bytes at a revision (None when absent) through the hardened git read, or raise CannotCheck."""
    try:
        listing = read(repo, "ls-tree", "--long", "-z", "--end-of-options", revision, "--", path)
    except subprocess.TimeoutExpired as error:
        raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
    if listing.returncode != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {git_message(listing)}")
    for entry in listing.stdout.decode("utf-8", "surrogateescape").split("\0"):
        name = entry.partition("\t")[2]
        if name != path:
            continue
        found = BLOB.match(entry)
        if not found:
            raise CannotCheck(f"{path} at {revision} is not a regular file")
        if int(found.group(2)) > MAX_FILE_BYTES:
            raise CannotCheck(f"{path} is over {MAX_FILE_BYTES} bytes")
        try:
            blob = read(repo, "cat-file", "blob", found.group(1))
        except subprocess.TimeoutExpired as error:
            raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
        if blob.returncode != 0:
            raise CannotCheck(f"git cannot read {path} at {revision}: {git_message(blob)}")
        return blob.stdout
    return None


def index_blob(repo, path):
    """Return a file's staged bytes (None when not staged) through the hardened git read, or raise CannotCheck."""
    try:
        listing = read(repo, "ls-files", "--stage", "-z", "--", path)
    except subprocess.TimeoutExpired as error:
        raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
    if listing.returncode != 0:
        raise CannotCheck(f"git cannot read {path} in the index: {git_message(listing)}")
    for entry in listing.stdout.decode("utf-8", "surrogateescape").split("\0"):
        head, _, name = entry.partition("\t")
        if name != path:
            continue
        mode, sha, stage = (head.split(" ") + ["", "", ""])[:3]
        if stage != "0":
            raise CannotCheck(f"{path} is unmerged in the index")
        if mode not in ("100644", "100664", "100755"):
            raise CannotCheck(f"{path} in the index is not a regular file")
        try:
            blob = read(repo, "cat-file", "blob", sha)
        except subprocess.TimeoutExpired as error:
            raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
        if blob.returncode != 0:
            raise CannotCheck(f"git cannot read {path} in the index: {git_message(blob)}")
        if len(blob.stdout) > MAX_FILE_BYTES:
            raise CannotCheck(f"{path} is over {MAX_FILE_BYTES} bytes")
        return blob.stdout
    return None


def git_message(result):
    """Return git's error as one line; a missing object says the loop's reads never fetch one."""
    text = " ".join(result.stderr.decode("utf-8", "replace").split())
    if missing_object(text):
        return "the repository lacks the object and the loop's git reads never fetch one (fetch the history yourself)"
    return text[:200] or "git failed"


def bytes_at_head(repo, head, path):
    """Return a file's bytes at the head commit, in the index (head is INDEX) or in the working tree; None if absent."""
    if head == INDEX:
        return index_blob(repo, path)
    if head:
        return blob_at(repo, head, path)
    try:
        return check_dependencies.bytes_in_worktree(repo, path)
    except NotChecked as error:
        raise CannotCheck(f"{path}: {error}") from error
