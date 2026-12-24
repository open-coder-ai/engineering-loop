"""What the loop's home keeps of a lean run's opening, where no agent writes: a copy of FACTS' list of the untracked
files that were there before the run, and their signatures, so that a change of one is said."""
import hashlib
import os

import close_witness
import gate_records
import loop_paths
import person_step
from lean_facts_tree import AT_OPEN
from gate_base import git
from loop_md import read_text, stop, untracked, write_atomic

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
    """Return {name: signature} of the untracked files the project holds now, secret-named ones too."""
    return {name: signature(os.path.join(repo, name)) for name in untracked(repo, build_output=True)}


def record(spec):
    """Return what was kept at the run's open: {"listed", "files"}, else {}."""
    return held(BEFORE, os.path.realpath(spec)) or {}


def first(spec, run, found):
    """Keep, once, the list FACTS noted in the run folder and the files' signatures."""
    if not record(spec):
        keep(BEFORE, os.path.realpath(spec), {"listed": read_text(os.path.join(run, AT_OPEN)), "files": found})


def names(spec):
    """Return the names that were there before the run."""
    return set(record(spec).get("files", {}))


def restore(spec, run):
    """Write the run folder's list from the record, so that a change made to the file does not count."""
    found = record(spec).get("listed")
    path = os.path.join(run, AT_OPEN)
    if found is not None and (not os.path.isfile(path) or read_text(path) != found):
        write_atomic(path, found)


def unstage(spec, repo):
    """Take a file that was there before the run out of the index again, where someone staged it as new."""
    staged = git(repo, "diff", "--cached", "--name-only", "--diff-filter=A", "--no-renames", "-z").split("\0")
    ours = sorted(names(spec) & set(staged))
    if ours:
        git(repo, "rm", "-q", "--cached", "--", *(f":(top,literal){name}" for name in ours))


def changed(spec, repo):
    """Return how many of the files that were there before the run are not as they were."""
    found = record(spec).get("files", {})
    return sum(signature(os.path.join(repo, name)) != was for name, was in found.items())


def told(spec, repo):
    """Return the line for the end that says so, or ''."""
    touched = changed(spec, repo)
    return (f"\nAlso tell the person: {touched} file(s) that were there before the run changed during it; they are not "
            "in the commit.") if touched else ""
