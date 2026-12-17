"""The loop gate's record names and file-name rules: the constants the other gate_records modules share."""
import os
import re


RECORDS = (".state.json", ".stop", ".lock", ".lock.break")  # hash record, stop request, driver lock and its breaker
MARK = ".session.json"
SANDBOXES = "dry-run-sandboxes.json"  # in the loop's home: the sandboxes the person's own dry-run command made
SEEN = "hook-seen.json"  # in the loop's home: the hook's own counts of what it saw, by repo and session
SEEN_DIR = "config-seen"  # in the loop's home: a file for each repo whose protected settings gate_confread has read
BASELINE = "config-baseline.json"  # in the loop's home: the protected git settings the gate first saw, by repo
GIT_NAME = re.compile(r"^(?:\.git|git~\d+)\Z", re.I)
REF_NAMES = ("refs", "packed-refs", "packed-refs.lock", "packed-refs.new", "head", "head.lock", "reftable")


REMOVERS = ("rm", "unlink", "rmdir", "mv")
WRITERS = (*REMOVERS, "cp", "truncate", "shred", "tee", "dd", "install", "ln")
ACCEPT_RECORD = "close-review-accepted.json"  # in the loop's home: the rows a person accepted (close_review.py)
SPECS_NAMES = ("approval.json", "status.json")  # in a project folder of the specs repo: they say a repo has a project
BUILT = re.compile(r"\$|`")


DRIVE = re.compile(r"^[A-Za-z]:(?=[^:])")  # a drive letter before a drive-relative name: C:x is x on drive C


def plain(part):
    """Return a path part as the file system matches it: case folded, a drive letter before a name, trailing dots and
    spaces and an NTFS stream name dropped."""
    part = DRIVE.sub("", part, count=1)
    return part.split(":")[0].rstrip(" .").casefold() or part.casefold()


def present(path, lstat=os.lstat):
    """Say whether a file is there, or cannot be told: only a path that names nothing counts as absent."""
    try:
        lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True
    return True
