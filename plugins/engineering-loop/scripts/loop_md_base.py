"""Errors and messages the loop_md modules share: stop, shown, git_failed and the missing-git exit."""
import os
import sys

GIT_SECONDS = 120
# what git prints when an object a read needs is missing (the first when GIT_NO_LAZY_FETCH stops a fetch; the others
# are what gits that do not say so print)
MISSING_SIGNS = ("lazy fetching disabled", "bad object", "not a tree object", "unable to read tree", "could not read",
                 "unable to parse commit", "could not fetch", "missing blob", "missing tree", "is a promisor object",
                 "bad tree object", "unable to read", "transport '")  # the last: a git that ignores GIT_NO_LAZY_FETCH

def stop(message):
    """Exit 2 with a message: the input could not be read, so nothing was checked."""
    print(f"error: {message}", file=sys.stderr)
    sys.exit(2)


NO_GIT = "git is not installed or not on PATH, so nothing was checked; install git or put it on PATH, then run it again"


class GitMissing(FileNotFoundError):
    """No git binary is on PATH. A FileNotFoundError, so a caller that handled the crash handles this the same."""


def _say_git_missing(kind, value, trace, _previous=sys.excepthook):
    """Top-level handler: an uncaught GitMissing is one line and exit 2 (cannot check); anything else as before."""
    if not issubclass(kind, GitMissing):
        return _previous(kind, value, trace)
    sys.stdout.flush()
    print(f"error: {value}", file=sys.stderr)
    sys.stderr.flush()
    os._exit(2)


sys.excepthook = _say_git_missing  # chains to the hook already set (a distro's crash reporter, say)


def shown(text):
    """Return text with every control character written as an escape, so a name or a message prints on one line."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}" for c in text)


def missing_object(message):
    """Say whether git's error says an object it needed is missing (or that it may not fetch one)."""
    lowered = message.lower()
    return any(sign in lowered for sign in MISSING_SIGNS)


def git_failed(command, message):
    """Stop (cannot check) for a failed git read: git's own cause, and the way out when an object is missing."""
    lines = [line for line in message.splitlines() if line.strip()]
    if missing_object(message):
        failing = [line for line in lines if line.startswith(("fatal:", "error:"))] or lines or [""]
        cause = next((line for line in failing if missing_object(line)), failing[0])
        stop(f"cannot check {shown(command)}: the repository lacks an object it needs ({shown(cause)}), and the "
             "loop's git reads never fetch one (a repo's config can make that fetch run a command); fetch the history "
             "yourself, in a partial clone git fetch --refetch --no-filter <remote>, then run it again")
    stop(f"{shown(command)}: {'; '.join(shown(line) for line in lines)}")
