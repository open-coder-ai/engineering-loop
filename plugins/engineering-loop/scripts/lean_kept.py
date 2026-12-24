"""What the loop's home keeps for a lean run's opening, where no agent writes: the untracked files that were there
before the run, which are the person's and never the run's."""
import hashlib
import os

import close_witness
import gate_records
import loop_paths
import person_step
from gate_base import git
from loop_md import read_text, stop, untracked, write_atomic

AT_OPEN = "untracked-at-open"  # the name FACTS reads in the run folder
BEFORE = "lean_untracked"  # the record's key
WHOLE = 1_000_000  # bytes up to which a file is compared by content, above it by size and time


def held(key, name):
    """Return what the record in the loop's home holds, or None."""
    try:
        return close_witness.held().get(key, {}).get(name)
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the record in the loop's home ({error}); a person fixes or removes it")


def keep(key, name, value):
    """Keep one value in the record; every other key is written back as it was read."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        record = close_witness.held()
        record.setdefault(key, {})[name] = value
        person_step.write_file(close_witness.path(), record, gate_records.ACCEPT_RECORD)


def signature(path):
    """Return what changes when a file's content does, or '' when there is no such file."""
    if os.path.islink(path):
        return "link " + os.readlink(path)
    if not os.path.isfile(path):
        return ""
    if os.path.getsize(path) > WHOLE:
        return f"{os.path.getsize(path)} {os.stat(path).st_mtime_ns}"
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def before(repo):
    """Return {name: signature} of the untracked files the project holds now."""
    return {name: signature(os.path.join(repo, name)) for name in untracked(repo, build_output=True)}


def first(spec, found):
    """Keep the list taken at open; a second open keeps the first one."""
    if held(BEFORE, os.path.realpath(spec)) is None:
        keep(BEFORE, os.path.realpath(spec), found)


def names(spec):
    """Return the names that were there before the run."""
    return set(held(BEFORE, os.path.realpath(spec)) or {})


def restore(spec, run):
    """Write the run folder's list from the record, so that a change made to the file does not count."""
    found = held(BEFORE, os.path.realpath(spec))
    path = os.path.join(run, AT_OPEN)
    wanted = "\0".join(sorted(found or {}))
    if found is not None and (not os.path.isfile(path) or read_text(path) != wanted):
        write_atomic(path, wanted)


def unstage(spec, repo):
    """Take a file that was there before the run out of the index again, where someone staged it as new."""
    staged = git(repo, "diff", "--cached", "--name-only", "--diff-filter=A", "--no-renames", "-z").split("\0")
    ours = sorted(names(spec) & set(staged))
    if ours:
        git(repo, "rm", "-q", "--cached", "--", *(f":(top,literal){name}" for name in ours))


def changed(spec, repo):
    """Return how many of the files that were there before the run are not as they were."""
    found = held(BEFORE, os.path.realpath(spec)) or {}
    return sum(signature(os.path.join(repo, name)) != was for name, was in found.items())


def told(spec, repo):
    """Return the line for the end that says so, or ''."""
    touched = changed(spec, repo)
    return (f"\nAlso tell the person: {touched} file(s) that were there before the run changed during it; they are not "
            "in the commit.") if touched else ""
