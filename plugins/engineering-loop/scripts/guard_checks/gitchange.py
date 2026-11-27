"""Read a git range as a change through hardened git calls: no repo-controlled code runs, no replace ref applies."""
import collections
import os
import re
import subprocess

import loop_git
from loop_md import stop

from guard_checks.base import ChangedFile, data

HARDENED = [*loop_git.SAFE, "-c", f"core.hooksPath={os.devnull}", "--no-replace-objects"]
SNIFF = 8000
BOMS = (b"\xff\xfe", b"\xfe\xff")
RAW = re.compile(r"^:(\d+) (\d+) ([0-9a-f]+) ([0-9a-f]+) ([A-Z])\d*$")


def run_git(repo, *args, check=True):
    """Return a hardened git command's finished process (stdout as bytes) with no GIT_* variable, or stop on failure."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        done = subprocess.run([*HARDENED, "-C", repo, *args], capture_output=True, check=False, env=env)
    except OSError as error:
        stop(f"git cannot run: {error}")
    if check and done.returncode != 0:
        stop(f"git {' '.join(args)}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done


def lenient(raw):
    """Decode a blob as text without refusing: UTF-16 on a BOM, else UTF-8 with replacement (NULs dropped if any)."""
    if raw[:2] in BOMS:
        return raw.decode("utf-16", errors="replace")
    text = raw.decode("utf-8", errors="replace")
    return text.replace("\0", "") if b"\0" in raw[:SNIFF] else text


def read_blob(repo, sha, counts, limit):
    """Return (text, None) for a blob, (None, 'too-large') over the byte limit, (None, 'unreadable') when git cannot."""
    size = run_git(repo, "cat-file", "-s", sha, check=False)
    if size.returncode != 0 or not size.stdout.strip().isdigit():
        return None, "unreadable"
    if int(size.stdout) > limit:
        return None, "too-large"
    blob = run_git(repo, "cat-file", "blob", sha, check=False)
    if blob.returncode != 0:
        return None, "unreadable"
    raw = blob.stdout
    if raw[:2] in BOMS or b"\0" in raw[:SNIFF]:
        counts["decoded-leniently"] += 1
    else:
        try:
            return raw.decode("utf-8"), None
        except UnicodeDecodeError:
            counts["decoded-leniently"] += 1
    return lenient(raw), None


def resolve(repo, revision):
    """Return the full sha of the commit a revision names, or stop (a revision starting with - is refused)."""
    if revision.startswith("-"):
        stop(f"{revision!r} is not a revision")
    return run_git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}").stdout.decode("ascii", "replace").strip()


def raw_diff(repo, base, head):
    """Return the rows (old mode, new mode, old sha, new sha, status, old path, path) of git diff --raw base head."""
    out = run_git(repo, "diff", "--raw", "-z", "-M", "--no-abbrev", "--no-ext-diff", "--no-textconv",
                  base, head, "--").stdout.split(b"\0")
    rows, position = [], 0
    while position < len(out) and out[position]:
        head_match = RAW.match(out[position].decode("ascii", "replace"))
        if not head_match:
            stop(f"git diff --raw gave a row this scan cannot read: {out[position][:60]!r}")
        old_mode, new_mode, old_sha, new_sha, status = head_match.groups()
        names = 2 if status in "RC" else 1
        paths = [item.decode("utf-8", "surrogateescape") for item in out[position + 1:position + 1 + names]]
        rows.append((old_mode, new_mode, old_sha, new_sha, status, paths[0], paths[-1]))
        position += 1 + names
    return rows


def changed_files(repo, base, head):
    """Return (the change as ChangedFile rows, a Counter of skipped and leniently decoded files) for base..head."""
    base, head = resolve(repo, base), resolve(repo, head)
    limits = data("limits.json")
    limit, counts, change = limits["max_bytes"], collections.Counter(), []
    assets = set(limits["binary_extensions"])
    for old_mode, new_mode, old_sha, new_sha, status, old_path, path in raw_diff(repo, base, head):
        kind = {"A": "added", "D": "deleted", "R": "renamed", "C": "added"}.get(status, "modified")
        renamed = old_path if kind == "renamed" else None
        if "160000" in (old_mode, new_mode):
            counts["submodule"] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, "submodule"))
            continue
        if os.path.splitext(path.lower())[1] in assets:
            counts["binary-asset"] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, "binary-asset"))
            continue
        old, why_old = (None, None) if kind == "added" else read_blob(repo, old_sha, counts, limit)
        new, why_new = (None, None) if kind == "deleted" else read_blob(repo, new_sha, counts, limit)
        if why_new:
            counts[why_new] += 1
            old = None
        elif why_old:
            counts["old-" + why_old] += 1  # the new text is scanned; what was already there cannot be subtracted
        change.append(ChangedFile(path, old, new, kind, renamed, why_new))
    return change, counts
