"""Read the shell script a command runs and say whether it names git or gh."""
import os
import re
from gate_base import GITWORD, SHELLS
from gate_shell import program_name, shell_arguments


SHELL_SHEBANG = re.compile(rb"\b(?:ba|z|da|k)?sh\b")


SCRIPT_LIMIT = 256 * 1024


def script_of(tokens):
    """Return (kind, word) when a command runs a shell script: a shell's file, source, or a path; stdin has no word."""
    program, rest = program_name(tokens[0]), tokens[1:]
    if program in SHELLS:
        index, command, stdin = shell_arguments(rest)
        if any(token in ("--version", "--help") for token in rest[:index]) or command:
            return None
        if stdin or index >= len(rest) or rest[index] == "/dev/stdin":
            return ("stdin", None)
        return ("shell", rest[index])
    if tokens[0] in ("source", ".") and rest:
        return ("stdin", None) if rest[0] == "/dev/stdin" else ("shell", rest[0])
    return ("exec", tokens[0]) if "/" in tokens[0] or "\\" in tokens[0] else None


def mentioned(head, handle):
    """Say whether git or gh appears in what was read of a file, and in the rest of it up to a limit."""
    found, tail, size = bool(GITWORD.search(head.decode("utf-8", errors="replace"))), head[-16:], len(head)
    while not found and size < 256 * SCRIPT_LIMIT:
        chunk = handle.read(1 << 20)
        if not chunk:
            return False
        size += len(chunk)
        found = bool(GITWORD.search((tail + chunk).decode("utf-8", errors="replace")))
        tail = chunk[-16:]
    return found or size >= 256 * SCRIPT_LIMIT


def read_script(path, kind):
    """Return (state, text, mentions): ok with its text; unread (too big, outside its folder, or not readable) with
    whether it names git; missing; or none when it is not a shell script."""
    try:
        real, folder = os.path.realpath(path), os.path.realpath(os.path.dirname(path) or ".")
        with open(real, "rb") as handle:
            head = handle.read(SCRIPT_LIMIT + 1)
            if kind == "exec":
                first = head.split(b"\n", 1)[0]
                if not (SHELL_SHEBANG.search(first) if first.startswith(b"#!") else path.endswith(".sh")):
                    return "none", "", False
            if b"\0" in head:
                return "none", "", False
            if real.startswith(folder + os.sep) and len(head) <= SCRIPT_LIMIT:
                text = head.decode("utf-8", errors="replace")
                return "ok", text, bool(GITWORD.search(text))
            return "unread", "", mentioned(head, handle)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return "missing", "", False
    except OSError:
        return "unread", "", False
