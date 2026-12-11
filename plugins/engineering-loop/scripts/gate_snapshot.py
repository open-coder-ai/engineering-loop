"""The gate's stage-end check in folder mode: `loop_gate.py check snapshot --folder DIR --anchor HASH`.

Best-effort, as folder mode is: it reads the snapshot store the anchor covers, and the live folder only to look at the
type of a path (never its bytes). It exits 2 (could not check) when the store does not reach the anchor, names each
file the covered snapshot recorded as unreadable, and names a file that was a regular file in the snapshot before and
is now a link or a special file, which a snapshot drops from its manifest without a trace.
"""
import argparse
import contextlib
import io
import os
import stat
import sys

import folder_backend
import loop_paths


def unreadable_lines(entry):
    """Return one could-not-check line for each file a snapshot's log entry recorded as unreadable."""
    return [f"cannot check: {rel} was unreadable when the snapshot was taken, so it was not checked"
            for rel in folder_backend.unreadable_of(entry)]


def swapped_lines(real, state, entries, number):
    """Return a could-not-check line for each file of the snapshot before `number` that is now a link or special file.

    Such a file is skipped by a snapshot, so it silently leaves the manifest. A file that was never regular, a deleted
    one and a file turned into a folder are not named: a folder may hold them on purpose."""
    if number < 2:
        return []
    before = folder_backend.manifest_of(state, entries[number - 2][1])
    now = folder_backend.manifest_of(state, entries[number - 1][1])
    found = []
    for rel in sorted(set(before) - set(now)):
        try:
            mode = os.lstat(os.path.join(real, *rel.split("/"))).st_mode
        except OSError:
            continue
        if not stat.S_ISREG(mode) and not stat.S_ISDIR(mode):
            found.append(f"cannot check: {rel} was a regular file in snapshot {number - 1} and is now a link or a "
                         f"special file, so snapshot {number} does not hold it; if the link was meant, take a new "
                         "snapshot and verify against it, if not, put the regular file back")
    return found


def check_snapshot(folder, anchor):
    """Return (lines, exit code): 2 and a line each for a store that cannot be checked, an unreadable file or a
    swapped one, else 0. The entry checked is the newest one the anchor covers, as verify_folder reads it."""
    import verify_folder  # not at the top: verify_folder imports this module
    try:
        real, state = loop_paths.folder_state(folder)
        with contextlib.redirect_stdout(io.StringIO()):  # the store's own `ok:` line is not this verdict
            entries, number = verify_folder.covered(state, anchor)
        found = unreadable_lines(entries[number - 1][1]) + swapped_lines(real, state, entries, number)
    except (loop_paths.CannotCheck, verify_folder.Cannot, folder_backend.Stop) as error:
        return [f"cannot check: {error}".replace("cannot check: cannot check: ", "cannot check: ")], 2
    if found:
        return found, 2
    return [f"pass: the store reaches the anchor; snapshot {number} holds {entries[number - 1][1]['files']} files, "
            "none recorded unreadable; links and special files are not stored and are not checked"], 0


def run(args):
    """Print the verdict of `check snapshot`: lines on stdout (exit 0) or stderr (exit 2)."""
    lines, code = check_snapshot(args.folder or args.repo, args.anchor)
    for line in lines:
        print(line if code == 0 else f"error: {line}", file=sys.stdout if code == 0 else sys.stderr)
    return code
