"""The --log FILE of run_in_checkout.py and run_in_worktree.py: the whole output in a file, only its tail printed."""
import os
import stat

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
    start = next(n for n in range(len(parts)) if parts[n:n + 2] == [".run", "handoff"])
    spec = "/".join(path.replace("\\", "/").split("/")[:start]) or "/"
    if not any(os.path.isfile(os.path.join(spec, name)) for name in ("spec.md", "item.json")):
        stop(f"--log {path} is not in a spec folder's .run/handoff: {spec} holds no spec.md or item.json")
    walked = path.replace("\\", "/").split("/")
    for end in range(start + 1, len(walked) + 1):  # .run, .run/handoff, ... down to the file: none may be a link
        if os.path.islink("/".join(walked[:end]) or "/"):
            where = "/".join(walked[start:end])
            stop(f"--log {path} goes through a link ({where}): name a plain file in a plain folder")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags, 0o600)  # not truncated yet: it may be a name for a file elsewhere
    except OSError as error:
        stop(f"--log {path} cannot be written: {error.strerror}")
    found = os.fstat(descriptor)
    if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
        os.close(descriptor)
        stop(f"--log {path} is a link or not a plain file: name a file that has no other name")
    os.ftruncate(descriptor, 0)
    return os.fdopen(descriptor, "wb")


def tail(path, lines=TAIL_LINES):
    """Return the last lines of the file, and the note that says where the whole output is."""
    size = os.path.getsize(path)
    with open(path, "rb") as handle:
        handle.seek(max(0, size - TAIL_BYTES))
        text = handle.read().decode("utf-8", errors="replace").splitlines()
    shown = text[-lines:]
    cut = " (the end of it)" if size > TAIL_BYTES or len(text) > lines else ""
    return "\n".join(shown + [f"[full output, {size} bytes, in {path}{cut}]"])
