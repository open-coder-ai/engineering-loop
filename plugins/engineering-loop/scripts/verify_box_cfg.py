"""The pyvenv.cfg files the verify box reads beside a PATH folder: python looks for them there under any TMPDIR."""
import os
import re

from verify_box_scan import denied
from verify_box_sys import plain_config

KEYS = {"home", "include-system-site-packages", "version", "version_info", "executable", "command", "prompt",
        "implementation", "virtualenv", "uv", "extends-environment", "base-prefix", "base-exec-prefix",
        "base-executable"}  # the keys venv, virtualenv and uv write
LINE = re.compile(r"[A-Za-z0-9_.-]+[ \t]*=.*")  # a pyvenv.cfg line: key = value


def looks_like_config(head):
    """Say whether bytes are a pyvenv.cfg: only `key = value` lines (blank and # lines too), every key one KEYS names,
    and a `home` key (a .env or another settings file has keys that are not)."""
    try:
        lines = [line.strip() for line in head.decode("utf-8").splitlines() if line.strip()]
    except UnicodeDecodeError:
        return False
    keys = [line.split("=", 1)[0].strip().lower() for line in lines if not line.startswith("#")]
    return (all(LINE.fullmatch(line) for line in lines if not line.startswith("#")) and "home" in keys
            and all(key in KEYS for key in keys))


def look_at(path):
    """Return (st_dev, st_ino) when path is a plain pyvenv.cfg (plain_config, and it reads as one), else None. The
    file is opened without following a link and judged by the descriptor, so what is read is what was stat'ed."""
    flags = os.O_RDONLY
    for name in ("O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC", "O_BINARY"):  # a system without one has no such flag
        flags |= os.__dict__.get(name, 0)
    try:
        if not hasattr(os, "O_NOFOLLOW") and os.path.islink(path):  # Windows has no O_NOFOLLOW: a link is refused here
            return None
        handle = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(handle)
        if not plain_config(info):
            return None
        head = os.read(handle, 4097)
        return (info.st_dev, info.st_ino) if looks_like_config(head) else None
    except OSError:
        return None
    finally:
        os.close(handle)


def venv_configs(home, secrets, path_env, words, names):
    """Return {path: (st_dev, st_ino)} for the pyvenv.cfg files python looks for beside a PATH folder and beside its
    parent, that the box may read.

    python (site.py) calls isfile() on both before it opens one; Landlock does not stop that stat, so a file there the
    box cannot read ends python with PermissionError, whichever TMPDIR or folder the PATH entry is under. Each file
    is granted alone, read-only (never the folder around it, so never the home folder): named pyvenv.cfg, a plain
    file with one name, small, owned by this user or root, reading as `key = value` lines with a `home` key, and not
    a listed secret or one denied() refuses. The box pins each to its device and inode when it makes the rule.
    """
    found = {}
    for entry in path_env.split(os.pathsep):
        folder = os.path.realpath(entry) if os.path.isabs(entry) else ""
        for base in (folder, os.path.dirname(folder)) if folder else ():
            path = os.path.join(base, "pyvenv.cfg")
            if path not in found and not denied(path, home, secrets, words, names):
                ident = look_at(path)
                if ident:
                    found[path] = ident
    return found
