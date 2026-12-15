"""Name the python command that starts on this machine: python3, python or `py -3` (the first that runs, 3.9 or later)."""
import shutil
import subprocess
import sys

CANDIDATES = (("python3",), ("python",), ("py", "-3"))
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


def command():
    """Return words() as text, for a message or a command line a person or agent runs."""
    return " ".join(words())


if __name__ == "__main__":
    print(command())
