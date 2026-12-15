"""The --log FILE of run_in_checkout.py and run_in_worktree.py: the whole output in a file, only its tail printed."""
import os

import verify_checkout
from loop_md import stop

TAIL_LINES = 40
TAIL_BYTES = 65536


def open_log(path, checkout):
    """Return a binary file open for the command's output, or stop when the path is not a safe place for it.

    The file is under a `.run/handoff` folder (the spec folder's working files, never committed) and outside the
    checkout, which the command may change; a link in its place is refused, so the write goes only where it names.
    """
    path = os.path.abspath(path)
    parts = os.path.normcase(path).replace("\\", "/").split("/")
    if not any(parts[n:n + 2] == [".run", "handoff"] for n in range(len(parts))):
        stop(f"--log {path} is not under a .run/handoff folder: name a file in the spec folder's .run/handoff")
    if verify_checkout.inside(path, checkout):
        stop(f"--log {path} is inside the checkout the command runs in: name a file in the spec folder")
    if os.path.islink(path):
        stop(f"--log {path} is a link: name a plain file")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return open(path, "wb")
    except OSError as error:
        stop(f"--log {path} cannot be written: {error.strerror}")


def tail(path, lines=TAIL_LINES):
    """Return the last lines of the file, and the note that says where the whole output is."""
    size = os.path.getsize(path)
    with open(path, "rb") as handle:
        handle.seek(max(0, size - TAIL_BYTES))
        text = handle.read().decode("utf-8", errors="replace").splitlines()
    shown = text[-lines:]
    cut = " (the end of it)" if size > TAIL_BYTES or len(text) > lines else ""
    return "\n".join(shown + [f"[full output, {size} bytes, in {path}{cut}]"])
