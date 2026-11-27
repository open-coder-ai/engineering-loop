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


UNITS = {"utf-16-le": (b"\xff\xfe", 2), "utf-16-be": (b"\xfe\xff", 2), "utf-32-le": (b"\xff\xfe\x00\x00", 4),
         "utf-32-be": (b"\x00\x00\xfe\xff", 4), "utf-8-nul-dropped": (b"", 1)}


def plausible(raw):
    """Return the other readings worth trying: UTF-16 and UTF-32 on a BOM or on NUL bytes, NUL-dropped UTF-8."""
    if raw is None:
        return set()
    if b"\0" in raw[:SNIFF]:
        return set(UNITS)
    return {name for name, (bom, _) in UNITS.items() if bom and raw.startswith(bom)}


def decode(raw, name):
    """Return a blob read as one named encoding, its BOM dropped, bad bytes replaced; None when raw is None."""
    if raw is None:
        return None
    bom, size = UNITS[name]
    if name == "utf-8-nul-dropped":
        return raw.decode("utf-8", errors="replace").replace("\0", "")
    raw = raw[len(bom):] if bom and raw.startswith(bom) else raw
    return raw[:len(raw) - len(raw) % size].decode(name, errors="replace")


def read_raw(repo, sha, limit):
    """Return (bytes, None), or (None, 'too-large') over the byte limit (read first), or (None, 'unreadable')."""
    size = run_git(repo, "cat-file", "-s", sha, check=False)
    if size.returncode != 0 or not size.stdout.strip().isdigit():
        return None, "unreadable"
    if int(size.stdout) > limit:
        return None, "too-large"
    blob = run_git(repo, "cat-file", "blob", sha, check=False)
    return (blob.stdout, None) if blob.returncode == 0 else (None, "unreadable")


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
    counts, change, assets = collections.Counter(), [], set(limits["binary_extensions"])
    for old_mode, new_mode, old_sha, new_sha, status, old_path, path in raw_diff(repo, base, head):
        kind = {"A": "added", "D": "deleted", "R": "renamed", "C": "added"}.get(status, "modified")
        renamed = old_path if kind == "renamed" else None
        if "160000" in (old_mode, new_mode):
            counts["submodule"] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, "submodule"))
            continue
        old, why_old = (None, None) if kind == "added" else read_raw(repo, old_sha, limits["max_bytes"])
        new, why_new = (None, None) if kind == "deleted" else read_raw(repo, new_sha, limits["max_bytes"])
        if why_new:
            counts[why_new] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, why_new))
            continue
        if why_old:
            counts["old-" + why_old] += 1  # the new text is scanned; what was already there cannot be subtracted
        by_suffix = os.path.splitext(path.lower())[1] in assets
        names = [] if by_suffix else sorted(plausible(old) | plausible(new))
        text = [None if raw is None else raw.decode("utf-8", errors="replace") for raw in (old, new)]
        exact = all(raw is None or _strict(raw) for raw in (old, new))
        for reason, applies in (("decoded-leniently", not exact or names), ("binary-asset", by_suffix)):
            counts[reason] += 1 if applies else 0
        binary = by_suffix or any(raw and b"\0" in raw[:SNIFF] and raw[:2] not in BOMS for raw in (old, new))
        extra = tuple((decode(old, name), decode(new, name)) for name in names)
        change.append(ChangedFile(path, text[0], text[1], kind, renamed, None, binary, extra))
    return change, +counts


def _strict(raw):
    """Say whether bytes are valid UTF-8."""
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True
