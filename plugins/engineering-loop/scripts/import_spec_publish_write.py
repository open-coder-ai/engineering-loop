"""Write the staged files into the specs folder, whole or not at all (import_spec_publish)."""
import contextlib
import os
import sys
import tempfile

import check_backlog
import loop_paths
import loop_paths_below as below
from gate_base_files import denied_waiting, remove_waiting
from import_spec_publish_files import linked
from loop_md import stop

LOCK = ".import-spec.lock"
CREATE_FLAGS = os.O_BINARY if sys.platform == "win32" else os.O_NOFOLLOW  # a file is never created through a link
DIR_FD = os.open in os.supports_dir_fd  # decided at import: a test may swap os.open later


def private(path, flags):
    """Open a file that, if this creates it, only its owner reads: a spec draft is the person's own."""
    return os.open(path, flags, 0o600)


def refuse_unsafe(out, names=check_backlog.FILES):
    """Stop when the folder holds an approval or one of the files to write: an approved folder is never rewritten."""
    for where in (out, os.path.join(out, "project")):
        if os.path.exists(os.path.join(where, check_backlog.APPROVAL)):
            stop(f"{out} already holds {check_backlog.APPROVAL}: an approved project folder is never written over")
    for name in names:
        check_components(out, name)
    held = [name for name in names if os.path.lexists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


def check_components(out, name):
    """Stop when a folder on the way from out to the file (out itself excepted) is a link or leaves out."""
    path, real = out, os.path.realpath(out)
    for part in name.split("/")[:-1]:
        path, real = os.path.join(path, part), os.path.join(real, part)
        if linked(path) or (os.path.lexists(path) and os.path.realpath(path) != real):
            stop(f"{name}: {part} is a symbolic link or leaves {out}; import into a real folder")


def write_whole(out, files):
    """Write the files: a new folder is published by one rename, an existing one under a lock, no file replaced."""
    if os.path.isdir(out):
        return write_into(out, files)
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(dir=parent, prefix=".import-spec-")
    try:
        for name in files:
            os.makedirs(os.path.dirname(os.path.join(stage, name)), exist_ok=True)
            with open(os.path.join(stage, name), "wb", opener=private) as handle:
                handle.write(files[name])
        for root, folders, _ in os.walk(stage):
            for folder in folders:
                os.chmod(os.path.join(root, folder), 0o755)
        os.chmod(stage, 0o755)
        try:
            denied_waiting(os.rename, stage, out)
        except OSError as error:
            if not os.path.isdir(out):
                raise
            stop(f"{out} was created while the import ran ({error.strerror}); nothing was written: run it again")
    finally:
        loop_paths.rmtree(stage, ignore_errors=True)



def folder_fd(out, folder, made=None):
    """Return out/folder held open (a descriptor; on Windows a handle that stops a rename or delete), opened one
    component at a time without following a link; a folder that is missing is made when `made` is a list (its path is
    added to it), else the missing one raises."""
    held, path = below.open_dir(out), ""
    try:
        for part in [part for part in folder.split("/") if part]:
            path = f"{path}/{part}" if path else part
            try:
                step = below.open_child_dir(held, part)
            except FileNotFoundError:
                if made is None:
                    raise
                below.mkdir(held, part, 0o755)
                made.append(path)
                step = below.open_child_dir(held, part)
            below.close(held)
            held = step
    except BaseException:
        below.close(held)
        raise
    return held


def create_file(out, name, content, created, made):
    """Create out/name that did not exist and write it; the name goes in `created` once its creation succeeded."""
    folder, base = os.path.split(name)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | CREATE_FLAGS
    if below.supported():  # every folder and the file are opened below the one before: a swap for a link is refused
        parent = folder_fd(out, folder, made)
        try:
            target = below.open_file(parent, base, flags, 0o600) if not DIR_FD else os.open(base, flags, 0o600,
                                                                                           dir_fd=parent)
        finally:
            below.close(parent)
    else:  # neither kind of held folder on this system: the path checks stand in
        if folder and not os.path.isdir(os.path.join(out, folder)):
            os.makedirs(os.path.join(out, folder))
            made.append(folder)
        check_components(out, name)
        target = private(os.path.join(out, name), flags)
    created.append(name)
    with os.fdopen(target, "wb") as handle:
        handle.write(content)


def take_back(out, created, made):
    """Remove the files this import created and the folders it made, never following a link."""
    for name in [*created, *sorted(made, reverse=True)]:
        folder, base = os.path.split(name)
        with contextlib.suppress(OSError):
            if below.supported():
                parent = folder_fd(out, folder)
                try:
                    (below.rmdir if name in made else below.unlink)(parent, base)
                finally:
                    below.close(parent)
            elif not linked(os.path.join(out, folder)):
                (os.rmdir if name in made else os.remove)(os.path.join(out, name))


def write_into(out, data):
    """Write the files into an existing folder: serialised by a lock, each created only if absent, all or none.

    The lock names each file before it is created, so after an import is killed the next one refuses and names the
    files that import may have written; a person checks them, removes them and the lock.
    """
    lock = os.path.join(out, LOCK)
    try:
        handle = denied_waiting(os.open, lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | CREATE_FLAGS, 0o644)
    except FileExistsError:
        stop(stale_lock(out, lock))
    created, made = [], []
    try:
        refuse_unsafe(out, tuple(data))  # again, under the lock: a file written since is not written over
        for name in data:
            os.write(handle, (name + "\n").encode("utf-8"))
            create_file(out, name, data[name], created, made)
    except BaseException as error:
        take_back(out, created, made)
        if isinstance(error, OSError):
            stop(f"{error.filename or out}: {error.strerror}; nothing was written")
        raise
    finally:
        os.close(handle)
        with contextlib.suppress(OSError):
            remove_waiting(lock)


def stale_lock(out, lock):
    """Return the refusal for a lock left in out: the files the import that holds it may have written."""
    try:
        with open(lock, encoding="utf-8", errors="replace") as handle:
            listed = [name for name in handle.read().split() if not os.path.isabs(name) and ".." not in name.split("/")]
    except OSError:
        listed = []
    wrote = [name for name in dict.fromkeys(listed) if os.path.exists(os.path.join(out, name))]
    which = (f"check {', '.join(wrote)}, which it may have written, delete them, then delete the lock" if wrote
             else "delete the lock: it wrote none of the six files")
    return (f"{lock} exists: another import is writing to {out}, or one was stopped part way. "
            f"If none is running, {which}")
