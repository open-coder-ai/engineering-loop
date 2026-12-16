"""Open, list, make and remove names below an open folder: descriptors with dir_fd where the system has it, held folder
handles on Windows (loop_paths_win). The snapshot calls these and never names a platform."""
import os
import shutil
import stat
try:
    import fcntl
except ImportError:  # Windows: the lock is msvcrt's; the snapshot's own checks still refuse a lost update
    fcntl = None
try:
    import msvcrt
except ImportError:  # not Windows
    msvcrt = None

OPEN = os.open  # as imported: a caller that wraps os.open does not change what the system supports
DIR_FD = OPEN in os.supports_dir_fd  # decided at import, by capability
OPEN_DIR = os.O_RDONLY | (os.O_DIRECTORY | os.O_NOFOLLOW if DIR_FD else 0)
NO_FOLLOW = os.O_NOFOLLOW if DIR_FD else 0
READ_FLAGS = os.O_RDONLY | (os.O_NONBLOCK | os.O_NOFOLLOW if DIR_FD else 0)
CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | NO_FOLLOW


class Posix:
    """The descriptor calls, as the snapshot has always made them."""

    @staticmethod
    def open_dir(path):
        """Open a folder by path, refusing a link as its last name."""
        return os.open(path, OPEN_DIR)

    @staticmethod
    def open_child_dir(parent, name):
        """Open a folder below an open folder, refusing a link."""
        return os.open(name, OPEN_DIR, dir_fd=parent)

    @staticmethod
    def open_file(parent, name, flags, mode=0o600):
        """Open a file below an open folder; one created is made at 0600 and then given the mode asked for, never with
        a write bit for group or other (so no file is made world-readable or writable by the open itself)."""
        descriptor = os.open(name, flags, 0o600, dir_fd=parent)
        if flags & os.O_CREAT:
            try:
                os.fchmod(descriptor, mode & 0o755)
            except BaseException:
                os.close(descriptor)
                raise
        return descriptor

    @staticmethod
    def listdir(parent):
        """List an open folder."""
        return os.listdir(parent)

    @staticmethod
    def lstat(parent, name):
        """Stat a name itself below an open folder."""
        return os.lstat(name, dir_fd=parent)

    @staticmethod
    def mkdir(parent, name, mode=0o600):
        """Make a folder below an open folder."""
        os.mkdir(name, mode, dir_fd=parent)

    @staticmethod
    def unlink(parent, name):
        """Remove a file below an open folder."""
        os.unlink(name, dir_fd=parent)

    @staticmethod
    def rmdir(parent, name):
        """Remove an empty folder below an open folder."""
        os.rmdir(name, dir_fd=parent)

    @staticmethod
    def rename(parent, old, new):
        """Rename a name in one open folder, replacing a file."""
        os.rename(old, new, src_dir_fd=parent, dst_dir_fd=parent)

    @staticmethod
    def close(handle):
        """Close a folder or file descriptor."""
        os.close(handle)


def system():
    """Return the implementation this system has: descriptors, or the Windows handles (None where neither works)."""
    if DIR_FD:
        return Posix
    if os.name == "nt":
        import loop_paths_win
        try:
            return loop_paths_win.Windows(loop_paths_win.Kernel())
        except (ImportError, AttributeError, OSError):
            return None
    return None


IMPL = system()  # a test swaps this for the Windows calls on fakes


def supported():
    """Say whether this system can open names below an open folder at all."""
    return IMPL is not None


def open_dir(path):
    """Open and hold a folder by path."""
    return IMPL.open_dir(path)


def open_child_dir(parent, name):
    """Open and hold a folder below a held folder, never through a link."""
    return IMPL.open_child_dir(parent, name)


def open_file(parent, name, flags, mode=0o600):
    """Open a file below a held folder; return a descriptor (os.read, os.write, os.fstat and os.close work on it)."""
    return IMPL.open_file(parent, name, flags, mode)


def listdir(parent):
    """List a held folder."""
    return IMPL.listdir(parent)


def lstat(parent, name):
    """Stat a name itself below a held folder (a link reads as a link)."""
    return IMPL.lstat(parent, name)


def mkdir(parent, name, mode=0o600):
    """Make a folder below a held folder."""
    IMPL.mkdir(parent, name, mode)


def unlink(parent, name):
    """Remove a file below a held folder."""
    IMPL.unlink(parent, name)


def rmdir(parent, name):
    """Remove an empty folder below a held folder."""
    IMPL.rmdir(parent, name)


def rename(parent, old, new):
    """Rename a name in one held folder, replacing a file."""
    IMPL.rename(parent, old, new)


def close(handle):
    """Let go of a held folder or a file descriptor."""
    IMPL.close(handle)


def can_lock():
    """Say whether this system has a file lock the snapshot can take (flock, or msvcrt's on Windows)."""
    return fcntl is not None or msvcrt is not None


def lock_now(descriptor):
    """Take the lock on an open file without waiting; OSError when another process holds it. Closing frees it."""
    if fcntl is not None:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)  # one byte at the start of the file


def remove_tree(path):
    """Delete a folder tree, ignoring what cannot go. On Windows git writes its objects read-only and a read-only file
    cannot be deleted, so every file and folder is made writable first (a link is never followed)."""
    if os.name == "nt":
        for folder, names, files in os.walk(path):
            for name in names + files:
                try:
                    if not os.path.islink(os.path.join(folder, name)):
                        os.chmod(os.path.join(folder, name), stat.S_IWRITE)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)
