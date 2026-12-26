"""What a step of the loop calls around its work on the records (records_witness), with the loop's own home: `before` it
believes one, `write`, `append` and `remove` for the program's own, `after` for what people and agents wrote. The words
go to stderr; a copy that can't vouch stops the step."""
import os
import sys

import loop_paths
import records_place
import records_witness as witness
from loop_md import stop
from records_witness_files import moved


SAID = []  # the words of this process: a hook has another place to say them


def said(call, path, *args, **more):
    """Make a call of the witness and print its words; stop with its reason when it can't vouch for the records."""
    try:
        words = call(loop_paths.home(), path, *args, **more)
    except (loop_paths.NotSet, OSError) as error:
        stop(str(error))
    if words:
        SAID.append(words)
        print(words, file=sys.stderr)


def settled(path):
    """Save the new place of a project that was moved, before anything the loop's home holds of its runs is asked for:
    it is kept under their paths. Return the words that say so, or ''."""
    main = moved(loop_paths.home(), path)
    if not main:
        return ""
    import records_start  # here: it needs the small runs, and they need this module

    return records_start.settle(main)


def before(path):
    """Look at the records a path belongs to; what is not as the loop left it is put back."""
    said(lambda home, one: settled(one), path)
    said(witness.held, path)


def before_in(repo):
    """Look at the records inside the project of a repo, if it has some, before anything asks where they are."""
    root = loop_paths.production_root(repo)
    if root:
        before(os.path.join(records_place.main_root(root), records_place.FOLDER))


def after(path, step, start=False):
    """Take what people and agents wrote; `start`: begin a copy where there is none, as a full run does."""
    if start or witness.begun(loop_paths.home(), path):
        said(witness.seen, path, step)


def write(path, text, step, was=None):
    """Write one program record; `was`: the text the step built on."""
    said(witness.write, path, text, step, was=was)


def remove(path, step):
    """Take a record, or a folder of them, away for good."""
    if witness.begun(loop_paths.home(), path):
        return said(witness.remove, path, step)
    return loop_paths.rmtree(path)


def log_append(path, line):
    """Add a line to a run log. A small run in a project that never had a full one has no copy."""
    if witness.begun(loop_paths.home(), path):
        return said(witness.append, path, line, "the run log")
    with open(path, "a", encoding="utf-8", newline="\n") as handle:  # LF on Windows too
        return handle.write(line)


def log_write(path, text, was=None):
    """Write a run log anew: a repair, an amended line, the kept log."""
    if witness.begun(loop_paths.home(), path):
        return said(witness.write, path, text, "the run log", was=was)
    return loop_paths.write_atomic(path, text)


def rename(path, new, step, act):
    """Have a folder of records moved by act()."""
    if witness.begun(loop_paths.home(), path):
        return said(witness.rename, path, new, step, act)
    return act()


def own(path):
    """Say whether the loop's home keeps a copy of the records a path belongs to."""
    return witness.place_of(loop_paths.home(), path) is not None


def raw(path):
    """Return a record's text as it lies there, '' when there is none: what `was` is compared with."""
    return (witness.bytes_of(path) or b"").decode("utf-8", "surrogateescape")


def put(staged, target, step):
    """Move a program record that was written beside its place into it."""
    if not own(target):
        os.replace(staged, target)
        return
    write(target, raw(staged), step)
    os.remove(staged)
