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
from records_witness_store import NotNow, Unvouched


SAID = []  # the words of this process: a hook has another place to say them
UNCHECKED = "An earlier full run's notes can't be checked; this small run goes on without that check. {why}"
ONCE = "unchecked-said.tmp"  # in the small run's `.run/`, not kept in the copy: the words were said


def say(words):
    """Print words, and keep them for a hook."""
    SAID.append(words)
    print(words, file=sys.stderr)


def small_run(path):
    """Return the folder of the small run a path belongs to, else None."""
    folder = os.path.abspath(path)
    if os.path.basename(folder) == "run-log.jsonl":
        folder = os.path.dirname(folder)
    if os.path.basename(folder) == ".run":
        folder = os.path.dirname(folder)
    import lean_record  # here: it loads the runs' own modules
    return folder if lean_record.is_lean(folder) else None


def unchecked(folder, why):
    """Say once for a small run that the notes around it could not be checked."""
    marker = os.path.join(folder, ".run", ONCE)
    if not os.path.lexists(marker):
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(UNCHECKED.format(why=why) + "\n")
        say(UNCHECKED.format(why=why))


def said(call, path, *args, **more):
    """Make a call of the witness and print its words; stop with its reason when it can't vouch for the records. A small
    run is not stopped by what the copy holds of full ones: it is said once, and False is returned."""
    try:
        words = call(loop_paths.home(), path, *args, **more)
    except (loop_paths.NotSet, OSError) as error:
        folder = small_run(path) if isinstance(error, Unvouched) and not isinstance(error, NotNow) else None
        if folder is None or os.path.islink(path):
            stop(str(error))
        unchecked(folder, error)
        return False
    if words:
        say(words)
    return True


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
    if not (witness.begun(loop_paths.home(), path) and said(witness.remove, path, step)):
        loop_paths.rmtree(path)


def log_append(path, line):
    """Add a line to a run log. A small run in a project that never had a full one has no copy."""
    if not (witness.begun(loop_paths.home(), path) and said(witness.append, path, line, "the run log")):
        with open(path, "a", encoding="utf-8", newline="\n") as handle:  # LF on Windows too
            handle.write(line)


def log_write(path, text, was=None):
    """Write a run log anew: a repair, an amended line, the kept log."""
    if not (witness.begun(loop_paths.home(), path) and said(witness.write, path, text, "the run log", was=was)):
        loop_paths.write_atomic(path, text)


def rename(path, new, step, act):
    """Have a folder of records moved by act()."""
    if not (witness.begun(loop_paths.home(), path) and said(witness.rename, path, new, step, act)):
        act()


def own(path):
    """Say whether the loop's home keeps a copy of the records a path belongs to."""
    return witness.place_of(loop_paths.home(), path) is not None


def records_of(path):
    """Return the records folder a path lies in, for a command that names it."""
    return witness.place_of(loop_paths.home(), path).top.replace("\\", "/")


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
