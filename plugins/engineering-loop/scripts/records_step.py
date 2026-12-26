"""What a step of the loop calls around its work on the records (records_witness), with the loop's own home: `before` it
believes one, `write`, `append` and `remove` for the program's own, `after` for what people and agents wrote. The words
go to stderr; a copy that can't vouch stops the step."""
import os
import sys

import loop_paths
import records_place
import records_witness as witness
from loop_md import stop


def said(call, path, *args, **more):
    """Make a call of the witness and print its words; stop with its reason when it can't vouch for the records."""
    try:
        words = call(loop_paths.home(), path, *args, **more)
    except witness.Unvouched as error:
        stop(str(error))
    if words:
        print(words, file=sys.stderr)


def before(path):
    """Look at the records a path belongs to; what is not as the loop left it is put back."""
    said(witness.held, path)


def before_in(repo):
    """Look at the records inside the project of a repo, if it has some, before anything asks where they are."""
    root = loop_paths.production_root(repo)
    if root:
        before(os.path.join(records_place.main_root(root), records_place.FOLDER))


def after(path, step):
    """Take what people and agents wrote."""
    said(witness.seen, path, step)


def write(path, text, step, was=None):
    """Write one program record; `was`: the text the step built on."""
    said(witness.write, path, text, step, was=was)


def append(path, line, step):
    """Add a line to a program record."""
    said(witness.append, path, line, step)


def remove(path, step):
    """Take a record, or a folder of them, away for good."""
    said(witness.remove, path, step)


def rename(path, new, step, act):
    """Have a folder of records moved by act()."""
    said(witness.rename, path, new, step, act)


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
