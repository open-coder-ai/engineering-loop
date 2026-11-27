"""Read a git range as a change: the files, their old and new text, and the binary and huge ones counted."""
import collections
import subprocess

from loop_md import stop

from guard_checks.base import ChangedFile

HUGE = 1_000_000
SNIFF = 8000


def run_git(repo, *args):
    """Return a git command's stdout as bytes, or stop with git's message."""
    try:
        result = subprocess.run(["git", "-C", repo, *args], capture_output=True, check=False)
    except OSError as error:
        stop(f"git cannot run: {error}")
    if result.returncode != 0:
        stop(f"git {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def read_text(repo, revision, path):
    """Return (text, None) for a file at a revision, (None, why) when binary, huge or unreadable."""
    done = subprocess.run(["git", "-C", repo, "show", f"{revision}:{path}"], capture_output=True, check=False)
    if done.returncode != 0:
        return None, "unreadable"
    raw = done.stdout
    if len(raw) > HUGE:
        return None, "huge"
    if b"\0" in raw[:SNIFF]:
        return None, "binary"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "binary"


def changed_files(repo, base, head):
    """Return (the change as ChangedFile rows, a Counter of skipped files) for base..head, read with git."""
    for revision in (base, head):
        if revision.startswith("-"):
            stop(f"{revision!r} is not a revision")
        run_git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}")
    tokens = run_git(repo, "diff", "--name-status", "-z", "-M", "--no-ext-diff", base, head).decode("utf-8", "replace")
    tokens, skipped, change = tokens.split("\0"), collections.Counter(), []
    position = 0
    while position < len(tokens) and tokens[position]:
        status = tokens[position][0]
        old_path = path = tokens[position + 1]
        position += 2
        if status in "RC":
            path = tokens[position]
            position += 1
        kind = {"A": "added", "D": "deleted", "R": "renamed", "C": "added"}.get(status, "modified")
        old, why_old = (None, None) if kind == "added" else read_text(repo, base, old_path)
        new, why_new = (None, None) if kind == "deleted" else read_text(repo, head, path)
        why = why_old or why_new
        if why:
            skipped[why] += 1
            old = new = None
        change.append(ChangedFile(path, old, new, kind, old_path if kind == "renamed" else None, why))
    return change, skipped
