"""The files the gate refuses a write, delete or move of, by a file tool or a shell command it reads:
the driver's records in the loop's home, and the files git keeps its refs in.

In the loop's home, under project-run/: <project>-<tag>.state.json (the hash record), <project>-<tag>.stop (the stop
request; `project_run.py stop` writes it in its own process) and <project>-<tag>-sessions/<item>.session.json (the
marker of an item's live session); and in the home itself
dry-run-sandboxes.json, which dry_run.py writes, and hook-seen.json, which the hook writes. The hash record is
written when a project starts and stays until the next one of that name starts, so it also says a repo has a project
(project_records, present); the driver's lock beside it, <project>-<tag>.lock, says so too while a driver runs,
and is not protected. In a git folder: refs/**, packed-refs, HEAD, reftable/** and each linked
worktree's HEAD and refs: a write there moves a branch with no git command, so a project branch could move outside
`project_step.py run`. A git folder is known by its name (.git, in any case), so a bare repository or a git folder
given another name is not seen (gate-layers.md).
"""
import hashlib
import os
import re

RECORDS = (".state.json", ".stop")
MARK = ".session.json"
SANDBOXES = "dry-run-sandboxes.json"  # in the loop's home: the sandboxes the person's own dry-run command made
SEEN = "hook-seen.json"  # in the loop's home: the hook's own counts of what it saw, by repo and session
GIT_NAME = re.compile(r"^(?:\.git|git~\d+)\Z", re.I)
REF_NAMES = ("refs", "packed-refs", "packed-refs.lock", "packed-refs.new", "head", "head.lock", "reftable")


def plain(part):
    """Return a path part as the file system matches it: case folded, trailing dots and spaces and an NTFS stream
    name dropped."""
    return part.split(":")[0].rstrip(" .").casefold() or part.casefold()


def home_record(path, home):
    """Return the name of the driver's record a resolved path is, in the loop's home, else None."""
    run = os.path.normcase(os.path.realpath(os.path.join(home, "project-run")))
    folder, name = os.path.split(os.path.normcase(path))
    name = plain(name)
    if folder == run and name.endswith(RECORDS):
        return name
    if os.path.dirname(folder) == run and name.endswith(MARK):
        return name
    return None


def holds_records(path, home):
    """Say whether a resolved path is a folder the driver's records are in: project-run or one of its folders, or
    the loop's home, or a folder above it, while the home exists."""
    top = os.path.normcase(os.path.realpath(home))
    run = os.path.join(top, "project-run")
    path = os.path.normcase(path).rstrip(os.sep) or os.sep
    above = os.path.isdir(top) and (top + os.sep).startswith(path.rstrip(os.sep) + os.sep)
    return path == run or above or os.path.dirname(path) == run and os.path.isdir(path)


def project_records(folder, home):
    """Return the paths of the hash record and the lock the driver keeps in the loop's home for the project whose
    folder in the specs repo this is, as project_run.context names them."""
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
    start = os.path.join(home, "project-run", f"{os.path.basename(folder)}-{tag}")
    return [start + ".state.json", start + ".lock"]


def present(path, lstat=os.lstat):
    """Say whether a file is there, or cannot be told: only a path that names nothing counts as absent."""
    try:
        lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True
    return True


def record_ids(home):
    """Return the (device, inode) of each record in the loop's home, to catch a hard link to one."""
    found, run = set(), os.path.join(home, "project-run")
    try:
        entries = list(os.scandir(run))
    except OSError:
        return found
    paths = [entry.path for entry in entries]
    for entry in entries:
        try:
            paths += [os.path.join(entry.path, name) for name in os.listdir(entry.path)] \
                if os.path.isdir(entry.path) else []
        except OSError:
            pass
    for path in paths:
        if home_record(os.path.realpath(path), home):
            try:
                stat = os.stat(path)  # entry.stat() gives a file id of 0 on Windows
                found.add((stat.st_dev, stat.st_ino))
            except OSError:
                pass
    return found


def ref_file(path, above=False):
    """Return (the repo's folder, the file's name inside its git folder) when a path is a file git keeps refs in, or
    with above (a delete or a move) a folder that holds them: the git folder itself, refs or worktrees; else None."""
    parts = re.split(r"[\\/]+", path.rstrip("\\/"))
    at = next((index for index, part in enumerate(parts) if GIT_NAME.match(plain(part))), None)
    if at is None:
        return None
    rest = [plain(part) for part in parts[at + 1:]]
    if rest[:1] == ["worktrees"] and len(rest) > 2:
        rest = rest[2:]
    elif rest[:1] == ["worktrees"]:
        rest = [] if above else ["worktrees"]
    if rest and rest[0] not in REF_NAMES or not rest and not above:
        return None
    if rest in (["refs"], ["reftable"]) and not above and os.path.isdir(path):
        return None  # a write of the folder itself writes no ref
    top = os.sep.join(parts[:at]) or os.sep
    return top, "/".join(parts[at:])
