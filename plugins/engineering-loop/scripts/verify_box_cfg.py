"""The pyvenv.cfg files the verify box reads beside a PATH folder: python looks for them there under any TMPDIR."""
import os
import stat

from verify_box_scan import denied

VENV_CFG_SIZE = 4096  # a pyvenv.cfg is a few lines; a bigger file is not one


def venv_configs(home, secrets, path_env, words, names):
    """Return the pyvenv.cfg files python looks for beside a PATH folder and beside its parent, that the box may read.

    python (site.py) calls isfile() on both before it opens one; Landlock does not stop that stat, so a file there the
    box cannot read ends python with PermissionError, whichever TMPDIR or folder the PATH entry is under. Each file
    is granted alone, read-only (never the folder around it, so never the home folder): a plain file of that name,
    no link, small, and not a listed secret or one denied() refuses.
    """
    found = []
    for entry in path_env.split(os.pathsep):
        folder = os.path.realpath(entry) if os.path.isabs(entry) else ""
        for base in (folder, os.path.dirname(folder)) if folder else ():
            path = os.path.join(base, "pyvenv.cfg")
            try:
                info = os.lstat(path)
            except OSError:
                continue
            plain = stat.S_ISREG(info.st_mode) and info.st_size <= VENV_CFG_SIZE
            if plain and path not in found and not denied(path, home, secrets, words, names):
                found.append(path)
    return found
