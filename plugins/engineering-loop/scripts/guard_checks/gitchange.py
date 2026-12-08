"""Read a git range as a change through hardened git calls: no repo-controlled code runs, no replace ref applies."""
import collections
import os
import re
import subprocess

import loop_git
import loop_paths
from loop_md import git_failed, no_programs, stop

from guard_checks.base import ChangedFile, data
from guard_checks.blobs import Blobs

HARDENED = [*loop_git.SAFE, "-c", f"core.hooksPath={os.devnull}", "--no-replace-objects"]
SNIFF = 8000
BOMS = (b"\xff\xfe", b"\xfe\xff")
RAW = re.compile(r"^:(\d+) (\d+) ([0-9a-f]+) ([0-9a-f]+) ([A-Z])\d*$")


def run_git(repo, *args, check=True):
    """Return a hardened git command's finished process (stdout as bytes) with no caller GIT_* variable, or stop.

    Hardened as loop_paths.harden says (in a specs repo, hooks, programs and config kept out and the config checked;
    git pinned to the repo itself), and run without any program the repository's config names (loop_md.filters_off).
    """
    env, args = loop_git.stripped_env(args), no_programs(args)
    try:
        made = set(loop_paths.SNAPSHOTS)
        argv, env = loop_paths.harden([*HARDENED, "-C", repo, *args], None, env, snapshot="lenient",
                                       programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL,
                                  capture_output=True, check=False, env=env, timeout=loop_paths.GIT_LIMIT)
        except BaseException:
            end(False)
            raise
        end(True)
    except loop_paths.NotSet as error:
        stop(str(error))
    except subprocess.TimeoutExpired:
        stop("git did not finish in time (a pipe where git reads a file of the repository?)")
    except OSError as error:
        stop(f"git cannot run: {error}")
    if check and done.returncode != 0:
        git_failed(f"git {' '.join(args)}", done.stderr.decode("utf-8", "replace"))
    return done


def stripped(raw):
    """Return the bytes with every NUL removed, read as latin-1: UTF-16 and UTF-32 of ASCII become ASCII."""
    return None if raw is None else raw.replace(b"\0", b"").decode("latin-1")


def resolve(repo, revision):
    """Return the full sha of the commit a revision names, or stop (a revision starting with - is refused)."""
    if revision.startswith("-"):
        stop(f"{revision!r} is not a revision")
    return run_git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}").stdout.decode("ascii", "replace").strip()


def empty_tree(repo):
    """Return the id of the empty tree in the repository's hash (git hashes empty standard input as a tree)."""
    return run_git(repo, "hash-object", "-t", "tree", "--stdin").stdout.decode("ascii", "replace").strip()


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
    """Return (the change as ChangedFile rows, a Counter of skipped and leniently decoded files) for base..head.

    A base of None is the empty tree: every file of head is added.
    """
    head = resolve(repo, head)
    base = empty_tree(repo) if base is None else resolve(repo, base)
    limits = data("limits.json")
    counts, change, assets = collections.Counter(), [], set(limits["binary_extensions"])
    blobs = Blobs(HARDENED, repo, loop_git.stripped_env(("cat-file",)))
    try:
        return read_change(repo, base, head, blobs, limits, counts, change, assets)
    finally:
        blobs.close()


def read_change(repo, base, head, blobs, limits, counts, change, assets):
    """Return (the change, the counts) for base..head, reading each blob through the one batch process."""
    rows, held = raw_diff(repo, base, head), 0
    if len(rows) > limits["max_files"]:
        stop(f"the change has {len(rows)} changed files, over the scan's budget of {limits['max_files']}")
    for old_mode, new_mode, old_sha, new_sha, status, old_path, path in rows:
        kind = {"A": "added", "D": "deleted", "R": "renamed", "C": "added"}.get(status, "modified")
        renamed = old_path if kind == "renamed" else None
        if "160000" in (old_mode, new_mode):
            counts["submodule"] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, "submodule"))
            continue
        old, why_old = (None, None) if kind == "added" else blobs.get(old_sha, limits["max_bytes"])
        new, why_new = (None, None) if kind == "deleted" else blobs.get(new_sha, limits["max_bytes"])
        held += sum(len(raw) for raw in (old, new) if raw is not None)
        if held > limits["max_total_bytes"]:
            stop(f"the change's files add up to over the scan's budget of {limits['max_total_bytes']} bytes")
        if why_new:
            counts[why_new] += 1
            change.append(ChangedFile(path, None, None, kind, renamed, why_new))
            continue
        if why_old:
            counts["old-" + why_old] += 1  # the new text is scanned; what was already there cannot be subtracted
        by_suffix = os.path.splitext(path.lower())[1] in assets
        text = [None if raw is None else raw.decode("utf-8", errors="replace") for raw in (old, new)]
        nul = any(raw is not None and b"\0" in raw for raw in (old, new))
        odd = nul or not all(raw is None or _strict(raw) for raw in (old, new))
        for reason, applies in (("decoded-leniently", odd), ("binary-asset", by_suffix)):
            counts[reason] += 1 if applies else 0
        binary = by_suffix or any(raw and b"\0" in raw[:SNIFF] and raw[:2] not in BOMS for raw in (old, new))
        extra = ((stripped(old), stripped(new)),) if nul else ()
        change.append(ChangedFile(path, text[0], text[1], kind, renamed, None, binary, extra))
    return change, +counts


def _strict(raw):
    """Say whether bytes are valid UTF-8."""
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def head_files(repo, head, names, limit, total):
    """Return ((path, text) read, (path, why) not read) for the files at head named in names; no object is fetched."""
    done = run_git(repo, "ls-tree", "-r", "-z", "--full-tree", resolve(repo, head), check=False)
    if done.returncode != 0:
        raise OSError(f"git ls-tree: {done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    env = loop_git.stripped_env(("cat-file",))  # a blob a partial clone lacks stays absent
    found, skipped, held, blobs = [], [], 0, None
    try:
        for row in done.stdout.split(b"\0"):
            info, _, path = row.partition(b"\t")
            words = info.split()
            name = path.decode("utf-8", "surrogateescape")
            if len(words) != 3 or words[1] != b"blob" or os.path.basename(name) not in names:
                continue
            blobs = blobs or Blobs(HARDENED, repo, env)
            raw, why = blobs.get(words[2].decode("ascii", "replace"), limit)
            if why == "unreadable":
                blobs.close()
                blobs = None  # a missing object can end the batch process: start a new one for the next file
            if raw is not None and held + len(raw) > total:
                raw, why = None, "past-the-total"
            if raw is None:
                skipped.append((name, why))
                continue
            held += len(raw)
            found.append((name, raw.decode("utf-8", errors="replace")))
    finally:
        if blobs:
            blobs.close()
    return found, skipped
