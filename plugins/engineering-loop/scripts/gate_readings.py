"""The second reading of a command on Windows: as Git Bash runs it, with a backslash as an escape and ~ as $HOME."""
import contextlib
import os
import re

READING = {"git_bash": False}
WINDOWS = os.name == "nt"


def own_backslashes(word):
    """Return a word with a Windows drive or UNC path written with slashes, as its backslashes are the path's own; any
    other word, and every word elsewhere, as it is."""
    return word.replace("\\", "/") if WINDOWS and re.match(r"[A-Za-z]:\\|\\\\", word) else word


@contextlib.contextmanager
def as_git_bash():
    """Read commands as Git Bash runs them while inside: a backslash escapes, ~ is $HOME (Python takes USERPROFILE)."""
    saved, home = os.environ.get("USERPROFILE"), os.environ.get("HOME")
    READING["git_bash"] = True
    if home:
        os.environ["USERPROFILE"] = home
    try:
        yield
    finally:
        READING["git_bash"] = False
        if home:
            if saved is None:
                os.environ.pop("USERPROFILE", None)
            else:
                os.environ["USERPROFILE"] = saved


def keeps_backslashes(windows):
    """Say whether a backslash that is part of a path stays in the word: on Windows, except in the Git Bash reading."""
    return windows and not READING["git_bash"]
