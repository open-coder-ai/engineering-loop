"""Reads of what a commit holds, from check_tests_locked.py (H5 split, moved unchanged)."""
import hashlib
import os
import re
from check_tests_locked_files import HistoryUnreadable
from check_tests_locked_git import REGULAR_MODES, digest_at, digests, git_run, mode_and_blob_at

FULL_SHA = re.compile(r"[0-9a-f]{40}")


def shallow_cut(repo, tips):
    """Say whether a shallow clone's cut-off lies under a tip, so its history is not whole; raises if it cannot say."""
    found = git_run(repo, ["rev-parse", "--is-shallow-repository"], text=True, encoding="utf-8", errors="replace")
    if found.returncode != 0:
        raise HistoryUnreadable("git could not say whether this clone is shallow")
    if found.stdout.strip() != "true":
        return False
    where = git_run(repo, ["rev-parse", "--path-format=absolute", "--git-path", "shallow"], text=True,
                    encoding="utf-8", errors="replace")
    try:
        with open(where.stdout.strip(), encoding="ascii") as handle:
            cut = handle.read().split()
    except (OSError, UnicodeDecodeError) as error:
        raise HistoryUnreadable("the shallow file of this clone cannot be read") from error
    return any(git_run(repo, ["merge-base", "--is-ancestor", commit, tip]).returncode != 1
               for commit in cut for tip in tips)


def blobs_in_history(repo, tips, names):
    """Return {path: {blob id}} for every regular-file version the paths have in any commit reachable from the tips.

    One git log over all the paths, with no commit cap; a merge counts against each parent. Raises HistoryUnreadable
    when git fails or the history is cut (a shallow clone), so an unread history is never read as an empty one.
    """
    if not names:
        return {}
    log = git_run(repo, ["log", "--format=", "-z", "--raw", "--no-abbrev", "--no-renames", "--full-history", "-m",
                         "--end-of-options", *tips, "--", *names], flags=["--literal-pathspecs"])
    if log.returncode != 0:
        raise HistoryUnreadable("git could not read the history of the locked tests")
    if shallow_cut(repo, tips):
        raise HistoryUnreadable("the history of this clone is cut short (a shallow clone)")
    fields = [field for field in log.stdout.split(b"\0") if field]
    found = {}
    for at in range(0, len(fields), 2):  # a record, then its path (which may itself begin with a colon)
        if at + 1 >= len(fields) or not fields[at].startswith(b":"):
            raise HistoryUnreadable("git log gave a record this reader does not know")
        parts = fields[at][1:].decode("ascii", "replace").split()
        if len(parts) < 5:
            raise HistoryUnreadable("git log gave a record this reader does not know")
        if parts[1] in REGULAR_MODES and parts[4][0] != "D":
            found.setdefault(fields[at + 1].decode("utf-8", "surrogateescape"), set()).add(parts[3])
    return found


def held_content(repo, tips, wanted):
    """Return the paths of {path: {sha256}} whose content one of the hashes is in a commit reachable from the tips.

    Batched: one log for every path, one cat-file for every blob. HistoryUnreadable when the history cannot be read.
    """
    versions = blobs_in_history(repo, tips, sorted(wanted))
    blobs = sorted({blob for ids in versions.values() for blob in ids})
    if not blobs:
        return set()
    read = git_run(repo, ["cat-file", "--batch"], input="\n".join(blobs).encode() + b"\n")
    if read.returncode != 0:
        raise HistoryUnreadable("git could not read the blobs of the locked tests")
    hashes, at = {}, 0
    for blob in blobs:
        end = read.stdout.find(b"\n", at)
        fields = read.stdout[at:end].split() if end >= 0 else []
        if len(fields) != 3 or fields[0].decode() != blob or fields[1] != b"blob":
            raise HistoryUnreadable("git could not read a blob of the locked tests")
        size = int(fields[2])
        hashes[blob] = hashlib.sha256(read.stdout[end + 1:end + 1 + size]).hexdigest()
        at = end + size + 2
    return {name for name, ids in versions.items() if wanted[name] & {hashes[blob] for blob in ids}}


def reached(repo, head, files):
    """Say whether any (path, sha256) of a lock is the content of that path in a commit reachable from head.

    Exact (the whole history, no cap). A head that is no commit is False; a history that cannot be read in full
    raises HistoryUnreadable, so it is never read as "never held".
    """
    tips = [head or "HEAD"]
    if git_run(repo, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{tips[0]}^{{commit}}"]).returncode:
        return False
    return bool(held_content(repo, tips, {name: {value} for name, value in files.items()}))


def staged_digests(repo, names):
    """Return {name: sha256 of the blob in the index at stage 0}; a name that is unmerged, not a regular file or not
    readable is left out."""
    listing = git_run(repo, ["ls-files", "-s", "-z", "--", *names], flags=["--literal-pathspecs"])
    if listing.returncode != 0:
        return {}
    entries, count = {}, {}
    for record in listing.stdout.split(b"\0"):
        info, _, path = record.partition(b"\t")
        fields = info.split()
        if len(fields) == 3:
            name = path.decode("utf-8", "surrogateescape")
            count[name] = count.get(name, 0) + 1
            entries[name] = (fields[0].decode(), fields[1].decode(), fields[2].decode())
    ids = sorted({blob for name, (mode, blob, stage) in entries.items()
                  if count[name] == 1 and stage == "0" and mode in REGULAR_MODES})
    if not ids:
        return {}
    read = git_run(repo, ["cat-file", "--batch"], input="\n".join(ids).encode() + b"\n")
    hashes, at = {}, 0
    for blob in ids:
        end = read.stdout.find(b"\n", at)
        fields = read.stdout[at:end].split() if read.returncode == 0 and end >= 0 else []
        if len(fields) != 3 or fields[0].decode() != blob or fields[1] != b"blob":
            return {}
        size = int(fields[2])
        hashes[blob] = hashlib.sha256(read.stdout[end + 1:end + 1 + size]).hexdigest()
        at = end + size + 2
    return {name: hashes[blob] for name, (mode, blob, stage) in entries.items() if blob in hashes and count[name] == 1}


def modes_agree(repo, names, head=None):
    """Return the names whose file mode is the one their reference commits give them, so a chmod is an edit.

    The references are HEAD and the merge in progress for a commit, the parents of head otherwise: a name must have
    the mode it has in each of them that holds it, and a regular 100644 where none does.
    """
    if head:
        parents = git_run(repo, ["rev-list", "--parents", "-n", "1", "--end-of-options", head], text=True,
                          encoding="utf-8", errors="replace")
        refs = parents.stdout.split()[1:] if parents.returncode == 0 else None
        now = {name: mode_and_blob_at(repo, head, name)[0] for name in names}
    else:
        refs = ["HEAD", "MERGE_HEAD"]
        listing = git_run(repo, ["ls-files", "-s", "-z", "--", *names], flags=["--literal-pathspecs"])
        now = {}
        for record in listing.stdout.split(b"\0") if listing.returncode == 0 else []:
            info, _, path = record.partition(b"\t")
            fields = info.split()
            if len(fields) == 3 and fields[2] == b"0":
                now[path.decode("utf-8", "surrogateescape")] = fields[0].decode()
        kept = git_run(repo, ["config", "--bool", "core.fileMode"], text=True, encoding="utf-8", errors="replace")
        for name in list(now):  # commit -a takes the working tree's mode too: it must be the staged one
            try:
                executable = bool(os.lstat(os.path.join(repo, name)).st_mode & 0o111)
            except OSError:
                now[name] = None
                continue
            if kept.stdout.strip() != "false" and now[name] != ("100755" if executable else "100644"):
                now[name] = None
    if refs is None:
        return set()
    agreed = set()
    for name in names:
        modes = {mode_and_blob_at(repo, ref, name)[0] for ref in refs} - {None}
        if now.get(name) in REGULAR_MODES and (modes == {now[name]} or not modes and now[name] == "100644"):
            agreed.add(name)
    return agreed


def content_as_locked(repo, data, names, head=None):
    """Return the names whose content is a hash the project lock holds for that file: changing to it is no edit.

    With head, the content of the name in that commit. Without it (a commit), the staged blob, and the working-tree
    bytes git would commit (-a) must equal it too. A name whose content cannot be read, whose two differ or whose
    mode changed is left out. Only the hashes in the lock count: no correction of a spec folder's lock adds one.
    """
    wanted = {}
    for body in data["tasks"].values():
        for name, value in body["files"].items():
            wanted.setdefault(name, set()).add(value)
    names = [name for name in names if name in wanted]
    if head:
        same = {name for name in names if digest_at(repo, head, name) in wanted[name]}
    else:
        staged, working = staged_digests(repo, names), digests(repo, names)
        same = {name for name in names if staged.get(name) == working.get(name) and staged.get(name) in wanted[name]}
    return same & modes_agree(repo, sorted(same), head) if same else set()


def tips_of(repo, head):
    """Return the commits the checked state stands for: head, or HEAD and the merge in progress (the commit to be)."""
    names = [head] if head else ["HEAD", "MERGE_HEAD"]
    tips = []
    for name in names:
        found = git_run(repo, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}"],
                        text=True, encoding="utf-8", errors="replace")
        if found.returncode == 0 and found.stdout.strip():
            tips.append(found.stdout.strip())
        elif head or name == "HEAD":
            return None  # the state cannot be read, so no absence is excused
    return tips


def not_yet_here(repo, tips, owners, entries, cache):
    """Say whether a locked file that is absent belongs to items none of which has reached the checked state.

    An item has not reached it only when status.json records the item as merged at a full commit that git reads and
    that is no ancestor of any tip (cache holds each commit's answer). Whether a commit reachable from a tip ever
    held the locked content is asked afterwards, for every such file at once (held_content). Anything else (no
    record, a commit git cannot read, an ancestor) is a refusal, as before.
    """
    if not tips or not owners:
        return False
    for item, _ in owners:
        entry = entries.get(item) or {}
        commit = entry.get("commit")
        if entry.get("state") != "merged" or not isinstance(commit, str) or not FULL_SHA.fullmatch(commit):
            return False
        if commit not in cache:
            cache[commit] = git_run(repo, ["cat-file", "-e", f"{commit}^{{commit}}"]).returncode == 0 and all(
                git_run(repo, ["merge-base", "--is-ancestor", commit, tip]).returncode == 1 for tip in tips)
        if not cache[commit]:
            return False
    return True
