"""Remove a folder tree without recursion: shutil.rmtree recurses on a tree's depth before Python 3.13."""
import os
import stat


def remove(path, writable, onerror):
    """Delete path: open every folder (writable), unlink the files, then remove the folders from the bottom up.

    A failure goes to onerror(function, failed_path, error), which retries or raises, as shutil's does.
    """
    folders, pending = [], [path]
    while pending:
        here = pending.pop()
        try:
            is_folder = stat.S_ISDIR(os.lstat(here).st_mode)
            if is_folder:
                writable(here)
                folders.append(here)
                with os.scandir(here) as entries:
                    pending += [entry.path for entry in entries]
        except OSError:  # a folder that cannot be opened is reported when it is removed, as before
            continue
        if not is_folder:
            try:
                os.unlink(here)
            except OSError as error:
                onerror(os.unlink, here, error)
    for here in reversed(folders):
        try:
            os.rmdir(here)
        except OSError as error:
            onerror(os.rmdir, here, error)
