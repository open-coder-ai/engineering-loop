"""The git hooks' file work: the state of a hook file, and writing one whole or not at all."""
import os
import stat
import tempfile

from gate_base_files import replace_waiting
from gate_hooks import hook_state


def raw_text(path):
    """Return a file's text with its line endings as written, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


def own_hook_state(path):
    """Return 'absent', 'foreign', 'broken' (an empty file, or ours but not executable) or 'ours' for a hook file.

    A symlink is foreign: the install never writes through one. An empty file holds nothing to lose.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return "absent"
    if not stat.S_ISREG(info.st_mode):
        return "foreign"
    if info.st_size == 0:
        return "broken"
    if hook_state(path) != "ours":
        return "foreign"
    return "ours" if os.access(path, os.X_OK) else "broken"


def write_hook(folder, name, text):
    """Write one hook to a new file in its folder, with its final mode, then replace the hook with it."""
    if os.path.islink(folder):
        raise OSError(f"{folder} is a symlink")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            os.chmod(temporary, 0o755)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        replace_waiting(temporary, os.path.join(folder, name))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
