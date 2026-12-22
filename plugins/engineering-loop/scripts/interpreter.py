"""Name the python command that starts here: python3, python or `py -3` (the first that runs, 3.9 or later)."""
import os
import re
import shlex
import shutil
import subprocess
import sys

CANDIDATES = (("python3",), ("python",), ("py", "-3"))
PLAIN = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")  # a word no shell reads
EXPANDS = frozenset('"$`!')  # what a double-quoted word still expands or ends at
FLOOR = (3, 9)
CHECK = f"import sys; sys.exit(0 if sys.version_info >= {FLOOR} else 1)"


def runs(words):
    """Return True when the command words start an interpreter at the floor version or later."""
    if not shutil.which(words[0]):
        return False
    try:
        return subprocess.run([*words, "-c", CHECK], capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def words():
    """Return the command words of the first candidate that runs, else this process's own interpreter."""
    for candidate in CANDIDATES:
        if runs(candidate):
            return list(candidate)
    return [sys.executable or "python3"]


def path_word(path, windows=None):
    """Return a path as one word of a printed command. On Windows: forward slashes, and double quotes where it needs
    any, which cmd, PowerShell and Git Bash all read; shlex.quote elsewhere, and for what a double quote expands."""
    if os.name == "nt" if windows is None else windows:
        path = path.replace("\\", "/")
        if not PLAIN.fullmatch(path) and not EXPANDS.intersection(path):
            return f'"{path}"'
    return shlex.quote(path)


def command():
    """Return words() as text, for a message or a command line a person or agent runs."""
    return " ".join(path_word(word) for word in words())


def script_command(script, *rest):
    """Return the line that runs a plugin script by its path; the words after it are written as given."""
    return " ".join([command(), path_word(script), *rest])
