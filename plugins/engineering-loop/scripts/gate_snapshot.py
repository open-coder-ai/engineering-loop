"""The gate's stage-end check in folder mode: `loop_gate.py check snapshot --folder DIR --anchor HASH`.

Best-effort, as folder mode is: it reads the snapshot store, never the live folder. It exits 2 (could not check)
when the store does not reach the anchor, and names each file the newest snapshot recorded as unreadable as
could-not-check, never clean.
"""
import argparse
import contextlib
import io
import sys

import folder_backend
import loop_paths

NO_ANCHOR = "no anchor given: pass --anchor <hash> from `folder_backend.py head`"


def newest_unreadable(state):
    """Return the could-not-check lines for the newest snapshot's unreadable files, [] when there is none."""
    entries = folder_backend.chain(state)
    return unreadable_lines(entries[-1][1]) if entries else []


def unreadable_lines(entry):
    """Return one could-not-check line for each file a snapshot's log entry recorded as unreadable."""
    return [f"cannot check: {rel} was unreadable when the snapshot was taken, so it was not checked"
            for rel in folder_backend.unreadable_of(entry)]


def check_snapshot(folder, anchor):
    """Return (lines, exit code): 2 and a line each for a store that cannot be checked or an unreadable file, else 0."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # folder-check's own `ok:` line is not this verdict
            loop_paths.check_folder(argparse.Namespace(folder=folder, anchor=anchor))
        state = loop_paths.folder_state(folder)[1]
        unreadable = newest_unreadable(state)
    except (loop_paths.CannotCheck, folder_backend.Stop) as error:
        return [f"cannot check: {error}".replace("cannot check: cannot check: ", "cannot check: ")], 2
    if unreadable:
        return unreadable, 2
    return ["ok: the snapshot store reaches the anchor and every file in the newest snapshot was read"], 0


def run(args):
    """Print the verdict of `check snapshot`: lines on stdout (exit 0) or stderr (exit 2)."""
    lines, code = check_snapshot(args.folder or args.repo, args.anchor)
    for line in lines:
        print(line if code == 0 else f"error: {line}", file=sys.stdout if code == 0 else sys.stderr)
    return code
