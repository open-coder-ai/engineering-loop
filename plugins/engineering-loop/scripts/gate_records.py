"""The files the gate refuses a write, delete or move of, by a file tool or a shell command it reads:
the driver's records in the loop's home, and the files git keeps its refs in.

In the loop's home, under project-run/: <project>-<tag>.state.json (the hash record), <project>-<tag>.stop (the stop
request; `project_run.py stop` writes it in its own process) and <project>-<tag>-sessions/<item>.session.json (the
marker of an item's live session); and in the home itself
dry-run-sandboxes.json, which dry_run.py writes, and hook-seen.json, which the hook writes. The hash record is
written when a project starts and stays until the next one of that name starts, so it also says a repo has a project
(project_records, present); the driver's lock beside it, <project>-<tag>.lock, says so too while a driver runs,
and is protected as the record is. In a git folder: refs/**, packed-refs, HEAD, reftable/**, a stopped rebase's
git-rebase-todo (its exec and update-ref lines run when the rebase goes on) and each linked
worktree's HEAD and refs: a write there moves a branch with no git command, so a project branch could move outside
`project_step.py run`. A git folder is known by its name (.git, in any case), so a bare repository or a git folder
given another name is not seen (gate-layers.md).

Also here, one broad rule for these files, read with no shell grammar: a command line that names one of them
in any word and also holds a program that removes or writes files and may be given that word is refused whole.

The gate reads `rm <file>` by rm's own words. It does not follow a for loop, a function, `set --`, a variable or
`while read` to see which file the remover inside gets, so there the file's name and the remover are two separate
words of the line, and this rule reads only that: every word of the line (quotes dropped, braces expanded, a glob
matched on disk, the value after an =), and whether a remover or a writer may get it (aim): one of its own words is
not plain literal text, it sits in a loop's or a function's body, or xargs or find hands it words. A remover whose
words are all plain literals gets those and no others, so a read of a record beside `rm -f tmp.txt` passes. A word
that a program the gate reads by its own grammar takes as its operand (rm, mv, cp, tee, ...) is left to that
reading, so `cp <record> <copy>` is judged as a copy. A line that only reads (cat, ls, stat, git log, grep, a script
of this plugin) holds no remover and passes. What still gets past it is in gate-layers.md.

literal() gives a command line with its $'...', $"..." and ${name:-word} words as the text they may name, so the
file rules read `rm $'<record>'` as `rm <record>`; in_specs and project_folder say where a specs repo is.
"""
import hashlib
import os
import re

from gate_records_base import (  # noqa: F401
    ACCEPT_RECORD, BASELINE, BUILT, GIT_NAME, MARK, RECORDS, REF_NAMES, REMOVERS, SANDBOXES, SEEN, SEEN_DIR,
    SPECS_NAMES, WRITERS, plain, present,
)
from gate_records_scan import (  # noqa: F401
    CODED, CODED_WORD, DEFAULTED, END, ESCAPES, FEEDERS, INTO, NAME, NAMED_REFUSAL, TICK, UNPLAIN, Mark, aim,
    ansi, changes, literal, pieces, scan, spread,
)
from gate_records_where import (  # noqa: F401
    in_specs, inside, left, named, project_folder, record_folder, shaped,
)


STORE = "witness"  # the sealed store of each project, in the loop's home
STORE_REFUSAL = ("loop settings: {name} lies in the loop's sealed store, which only the plugin's own scripts write; no "
                 "command writes, moves or removes it ({how}).")


def in_store(path, home):
    """Say whether a resolved path is the sealed store's folder in the loop's home, or lies in it."""
    store = os.path.normcase(os.path.realpath(os.path.join(home, STORE)))
    return (os.path.normcase(path).rstrip(os.sep) + os.sep).startswith(store + os.sep)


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
    seen = os.path.join(top, SEEN_DIR)
    path = os.path.normcase(path).rstrip(os.sep) or os.sep
    above = os.path.isdir(top) and (top + os.sep).startswith(path.rstrip(os.sep) + os.sep)
    return path in (run, seen) or above or os.path.dirname(path) == run and os.path.isdir(path) \
        or os.path.dirname(path) == seen


def project_records(folder, home):
    """Return the paths of the hash record and the lock the driver keeps in the loop's home for the project whose
    folder in the specs repo this is, as project_run.context names them."""
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
    start = os.path.join(home, "project-run", f"{os.path.basename(folder)}-{tag}")
    return [start + ".state.json", start + ".lock"]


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


DEVICE_PREFIX = re.compile(r"^[\\/]{2}[?.][\\/](UNC[\\/])?", re.IGNORECASE)  # \\?\D:\x, \\.\D:\x, \\?\UNC\s\x
TODO_FILES = (["git-rebase-todo"], ["git-rebase-todo.backup"])


def ref_file(path, above=False):
    """Return (the repo's folder, the file's name inside its git folder) when a path is a file git keeps refs in, or
    with above (a delete or a move) a folder that holds them: the git folder itself, refs or worktrees; else None."""
    path = DEVICE_PREFIX.sub(lambda hit: os.sep * 2 if hit.group(1) else "", path, count=1)
    unc = os.sep if re.match(r"^[\\/]{2}[^\\/]", path) else ""  # \\server\share\repo: two separators lead it
    parts = re.split(r"[\\/]+", path.rstrip("\\/"))
    at = next((index for index, part in enumerate(parts) if GIT_NAME.match(plain(part))), None)
    if at is None:
        return None
    rest = [plain(part) for part in parts[at + 1:]]
    if rest[:1] in (["rebase-merge"], ["rebase-apply"]) and rest[1:2] in TODO_FILES:
        return unc + (os.sep.join(parts[:at]) or os.sep), "/".join(parts[at:])  # the todo list: it runs its lines
    if rest[:1] == ["worktrees"] and len(rest) > 2:
        rest = rest[2:]
    elif rest[:1] == ["worktrees"]:
        rest = [] if above else ["worktrees"]
    if rest and rest[0] not in REF_NAMES or not rest and not above:
        return None
    if rest in (["refs"], ["reftable"]) and not above and os.path.isdir(path):
        return None  # a write of the folder itself writes no ref
    return unc + (os.sep.join(parts[:at]) or os.sep), "/".join(parts[at:])
