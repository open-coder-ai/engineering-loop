"""The second reading of a command on Windows: as Git Bash runs it, with a backslash as an escape and ~ as $HOME."""
import contextlib
import os
import posixpath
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


def drive_path(value):
    """Return a Git Bash drive path /c/x as C:/x on Windows; any other value, and any value elsewhere, unchanged.

    A path from / with a . or .. part is folded as text first: /tmp/../d/x names the drive path /d/x."""
    path = value
    if os.name == "nt" and value.startswith("/") and {".", ".."} & set(value.split("/")):
        path = posixpath.normpath(value) + ("/" if value.endswith("/") else "")
    found = re.match(r"/([A-Za-z])(?:/(.*))?$", path, re.DOTALL) if os.name == "nt" else None
    return f"{found.group(1).upper()}:/{found.group(2) or ''}" if found else value


def git_bash_word(word):
    """Return a word as Git Bash hands it to a program, in that reading: a drive path, alone or after the = of an option
    or an assignment, as C:/x. Asked once variables are filled in, so a path built from pieces is read whole."""
    if not READING["git_bash"]:
        return word
    head, equals, value = word.partition("=")
    if equals and re.match(r"-|[A-Za-z_]\w*$", head):
        return head + equals + drive_path(value)
    return drive_path(word)


def keeps_backslashes(windows):
    """Say whether a backslash that is part of a path stays in the word: on Windows, except in the Git Bash reading."""
    return windows and not READING["git_bash"]
