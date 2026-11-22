"""Check that test files are unchanged since the tests commit or hand-over, and keep a lock of them to the merge."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from loop_md import git, read_text, stop

LOCK = "tests-lock.json"
CODE_WRITERS = ("implementer", "builder", "orchestrator")
MAX_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT = 120
HISTORY_SECONDS = 120
HISTORY_BYTES = 128 * 1024 * 1024
BLOB_BATCH = 50
BLOB_MODES = ("100644", "100755", "120000")
UNREADABLE = "the specs history could not be read in full"


def digest(repo, name):
    """Return the sha256 of a file in the repo, or None when it is absent."""
    try:
        with open(os.path.join(repo, name), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def handed_over(repo):
    """Return the files changed or added in the working tree since HEAD."""
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files.update(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
    return sorted(files)


def record(args):
    """Write the manifest of the handed-over test files and their hashes."""
    files = args.files or handed_over(args.repo)
    hashes = {name: digest(args.repo, name) for name in files}
    absent = [name for name, value in hashes.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if not hashes:
        stop("no test files to record: the working tree has no changes since HEAD")
    os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
    with open(args.manifest, "w", encoding="utf-8") as handle:
        json.dump({"files": hashes}, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"tests locked: recorded {len(hashes)} file(s) in {args.manifest}")
    return 0


def changed_since_manifest(repo, manifest):
    """Return (locked file count, files whose content differs from the manifest)."""
    try:
        hashes = json.loads(read_text(manifest))["files"]
    except (ValueError, KeyError, TypeError):
        stop(f"{manifest} is not a manifest written by 'record'")
    return len(hashes), sorted(name for name, value in hashes.items() if digest(repo, name) != value)


def changed_since_commit(repo, commit, head):
    """Return (locked file count, files the tests commit touched that differ at head or in the working tree)."""
    locked = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root", commit)
    if not locked:
        stop(f"commit {commit} changed no files")
    revisions = [commit, head] if head else [commit]
    return len(locked), sorted(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", *locked))


def check(args):
    """Compare the locked files with now; exit 1 when any changed."""
    if args.manifest:
        count, changed = changed_since_manifest(args.repo, args.manifest)
        since = f"hand-over ({args.manifest})"
    else:
        count, changed = changed_since_commit(args.repo, args.commit, args.head)
        since = f"tests commit {args.commit}"
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} file(s) since {since})")
        for name in changed:
            print(f"- {name}")
        return 1
    print(f"tests locked: ok ({count} file(s) unchanged since {since})")
    return 0


def lock_path(spec_dir):
    """Return the path of the kept tests lock in a spec folder."""
    return os.path.join(spec_dir, LOCK)


def load_lock(spec_dir):
    """Return the tests lock of a spec folder, empty when it has none; stop when the file is not a lock."""
    path = lock_path(spec_dir)
    if not os.path.exists(path):
        return {"tasks": {}, "changes": []}
    try:
        data = json.loads(read_text(path))
        data["tasks"], data["changes"] = dict(data["tasks"]), list(data["changes"])
        for task in data["tasks"].values():
            dict(task["files"])
    except (ValueError, KeyError, TypeError):
        stop(f"{path} is not a tests lock written by 'lock'")
    return data


def locked_files(data):
    """Return {file: sha256} over every task in the lock."""
    files = {}
    for task in data["tasks"].values():
        files.update(task["files"])
    return files


def digest_at(repo, revision, name):
    """Return the sha256 of a file as it is at a commit, or None when that commit does not have it."""
    result = subprocess.run(["git", "-C", repo, "show", f"{revision}:{name}"], capture_output=True, check=False,
                            timeout=GIT_TIMEOUT)
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None


def lock_differences(repo, spec_dir, head=None):
    """Return (locked file count, locked files whose content differs in the working tree or at head)."""
    files = locked_files(load_lock(spec_dir))
    now = (lambda name: digest_at(repo, head, name)) if head else (lambda name: digest(repo, name))
    return len(files), sorted(name for name, value in files.items() if now(name) != value)


def writes_code(agent):
    """Say whether a named approver is an agent that writes or commits the code, however the name is spelled."""
    name = re.sub(r"[\s_-]", "", agent.rsplit(":", 1)[-1]).lower()
    return name in CODE_WRITERS or name in tuple(f"{writer}agent" for writer in CODE_WRITERS)


class HistoryUnreadable(Exception):
    """The specs history could not be read in full: out of time, a blob over 2 MB, too much data, or git failed."""


def spec_key(folder):
    """Return the spec number (the NNN- prefix, as an int) of a folder name, or the whole name when it has none."""
    found = re.match(r"(\d+)-", folder)
    return int(found.group(1)) if found else folder


class History:
    """Every blob that was ever at project/**/verify.md or tests-lock.json in a commit reachable from HEAD."""

    def __init__(self, root, project, record=None, budget=None):
        """Read the history of one project folder completely; record(text) names a commit or None for a verify.md."""
        self.deadline = time.monotonic() + (HISTORY_SECONDS if budget is None else budget)
        self.root, self.record, self.used = root, record, 0
        self.locks, self.named = [], []
        self.shallow = self.run("rev-parse", "--is-shallow-repository").decode().strip() == "true"
        self.read(self.listing(project))
        self.named = list(dict.fromkeys(self.named))

    def run(self, *args, data=None):
        """Run git in the specs checkout within what is left of the budget; HistoryUnreadable when it cannot."""
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise HistoryUnreadable(UNREADABLE)
        try:
            done = subprocess.run(["git", "-c", "core.quotepath=off", "--literal-pathspecs", "-C", self.root, *args],
                                  input=data, capture_output=True, check=False, timeout=left)
        except (subprocess.TimeoutExpired, OSError) as error:
            raise HistoryUnreadable(UNREADABLE) from error
        if done.returncode != 0:
            raise HistoryUnreadable(UNREADABLE)
        return done.stdout

    def listing(self, project):
        """Return {blob: [path, ...]} for every blob any commit, merges and renames included, put at a wanted path."""
        names = ("tests-lock.json",) + (("verify.md",) if self.record else ())
        prefix = re.escape(project) + "/" if project else ""
        wanted = re.compile(prefix + r"(?:.*/)?(?:" + "|".join(re.escape(name) for name in names) + ")")
        out = self.run("log", "--full-history", "-m", "--raw", "--no-abbrev", "--no-renames", "-z", "--format=",
                       "HEAD", "--", project or ".")
        found, tokens, at = {}, out.split(b"\0"), 0
        while at < len(tokens) - 1:
            fields = tokens[at].split()
            if not tokens[at].startswith(b":") or len(fields) != 5:
                at += 1
                continue
            path = tokens[at + 1].decode("utf-8", "surrogateescape")
            at += 2
            blob = fields[3].decode()
            if fields[1].decode() in BLOB_MODES and set(blob) != {"0"} and wanted.fullmatch(path):
                found.setdefault(blob, []).append(path)
        return found

    def read(self, listing):
        """Read each listed blob once: every locks file into self.locks, every record's named commit into self.named."""
        blobs = list(listing)
        for start in range(0, len(blobs), BLOB_BATCH):
            chunk = blobs[start:start + BLOB_BATCH]
            sizes = self.run("cat-file", "--batch-check", data="\n".join(chunk).encode() + b"\n").splitlines()
            if len(sizes) != len(chunk) or any(not line.split()[-1:] or not line.split()[-1].isdigit()
                                               for line in sizes):
                raise HistoryUnreadable(UNREADABLE)
            if any(int(line.split()[-1]) > MAX_BYTES for line in sizes):
                raise HistoryUnreadable(UNREADABLE)
            self.used += sum(int(line.split()[-1]) for line in sizes)
            if self.used > HISTORY_BYTES:
                raise HistoryUnreadable(UNREADABLE)
            data, at = self.run("cat-file", "--batch", data="\n".join(chunk).encode() + b"\n"), 0
            for blob in chunk:
                end = data.index(b"\n", at)
                size = int(data[at:end].split()[2])
                self.take(listing[blob], data[end + 1:end + 1 + size])
                at = end + 1 + size + 1

    def take(self, paths, content):
        """Keep what a blob says: its lock when it was a tests-lock.json, the commit it names when a verify.md."""
        text = content.decode("utf-8", "replace")
        for path in paths:
            folder, name = path.rsplit("/", 1)[0] if "/" in path else "", path.rsplit("/", 1)[-1]
            if name == "verify.md":
                named = self.record(text)
                if named:
                    self.named.append(named)
                continue
            try:
                data = json.loads(text)
                tasks = {task: dict(held["files"]) for task, held in data["tasks"].items()}
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            kept = {"tasks": {task: {"files": files} for task, files in tasks.items()}}
            self.locks.append((spec_key(folder.rsplit("/", 1)[-1]), kept))

    def locks_of(self, folder):
        """Return the lock of every historical version in any folder with this folder's spec number, newest first."""
        key = spec_key(folder)
        return [data for found, data in self.locks if found == key]


def history_of(spec_dir, record=None):
    """Return the History of the project folder a spec folder is in; None when it is in no git repository."""
    folder = os.path.dirname(os.path.abspath(spec_dir))
    if not os.path.isdir(folder):
        return None
    try:
        top = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             errors="surrogateescape", check=False, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise HistoryUnreadable(UNREADABLE) from error
    if top.returncode != 0:
        return None
    root = os.path.realpath(top.stdout.strip())
    project = os.path.relpath(os.path.realpath(folder), root).replace(os.sep, "/")
    return History(root, "" if project == "." else project, record)


def committed_locks(spec_dir, history=None):
    """Return the lock as it was in every committed version at any path with this spec number, newest first."""
    if history is None:
        try:
            history = history_of(spec_dir)
        except HistoryUnreadable as error:
            stop(str(error))
    return [] if history is None else history.locks_of(os.path.basename(os.path.abspath(spec_dir)))


def entries_of(locks):
    """Return every (task, file) any of the lock versions held."""
    return {(task, name) for data in locks for task, held in data["tasks"].items() for name in held["files"]}


def approved_changes(data):
    """Return the (file, new hash) pairs the lock's own change record says a person approved."""
    return {
        (change.get("file"), change.get("to"))
        for change in data["changes"]
        if isinstance(change, dict) and change.get("reason") and change.get("approved_by")
        and not writes_code(str(change["approved_by"]))
    }


def hashes_held(history, data):
    """Return ({file: first hash held}, {file: every hash held}) over the old lock versions, oldest first, and now."""
    first, held = {}, {}
    for lock_was in [*reversed(history), data]:
        for name, value in locked_files(lock_was).items():
            first.setdefault(name, value)
            held.setdefault(name, set()).add(value)
    return first, held


def changed_in_history(spec_dir, locks=None):
    """Return the locked files that hold, now, a hash other than one an old lock version held, or dropped; sorted."""
    history = committed_locks(spec_dir) if locks is None else locks
    if not history or not os.path.exists(lock_path(spec_dir)):
        return []
    return sorted(name for name, values in hashes_held(history, load_lock(spec_dir))[1].items() if len(values) > 1)


def edited_in_lock(spec_dir, locks=None):
    """Return the locked files that have had a hash, now or in a committed lock, no approved change accounts for."""
    history = committed_locks(spec_dir) if locks is None else locks
    if not history or not os.path.exists(lock_path(spec_dir)):
        return []
    data = load_lock(spec_dir)
    approved = approved_changes(data)
    first, held = hashes_held(history, data)
    return [
        f"{name} has had another hash in the lock than the one first committed, with no approved change recorded"
        for name in sorted(held)
        if any(value != first[name] and (name, value) not in approved for value in held[name])
    ]


def dropped_from_lock(spec_dir, history=None):
    """Return what the lock no longer holds that a committed version of it did: the whole file, or entries."""
    locks = committed_locks(spec_dir, history)
    was = entries_of(locks)
    if not was:
        return []
    if not os.path.exists(lock_path(spec_dir)):
        return [f"{lock_path(spec_dir)} was committed in the specs repo and is gone"]
    tasks = load_lock(spec_dir)["tasks"]
    gone = [
        f"{task} no longer locks {name}"
        for task, name in sorted(was)
        if name not in tasks.get(task, {}).get("files", {})
    ]
    return gone + edited_in_lock(spec_dir, locks)


def files_to_lock(args):
    """Return {file: sha256} for the files a lock call names: a tests commit, a hand-over manifest, extra files."""
    files = {}
    if args.commit:
        touched = git(args.repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root",
                      args.commit)
        files.update({name: digest_at(args.repo, args.commit, name) for name in touched})
        files = {name: value for name, value in files.items() if value is not None}
        if not files:
            stop(f"commit {args.commit} holds no files to lock")
    if args.manifest:
        try:
            files.update(json.loads(read_text(args.manifest))["files"])
        except (ValueError, KeyError, TypeError):
            stop(f"{args.manifest} is not a manifest written by 'record'")
    extra = {name: digest(args.repo, name) for name in args.also}
    absent = [name for name, value in extra.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    files.update(extra)
    if not files:
        stop("nothing to lock: give --commit, --manifest or --also")
    return files


def lock(args):
    """Add a task's test files to the kept lock; a changed locked file needs a reason and an independent approver."""
    data, files = load_lock(args.spec_dir), files_to_lock(args)
    known = locked_files(data)
    moved = sorted(name for name, value in files.items() if name in known and known[name] != value)
    if moved:
        if not (args.reason and args.approved_by):
            print(f"tests locked: REFUSED ({len(moved)} file(s) are already locked with other content)")
            for name in moved:
                print(f"- {name}")
            print("A locked test changes only with --reason and --approved-by, from an agent that did not write the code.")
            return 1
        if writes_code(args.approved_by):
            print(f"tests locked: REFUSED ({args.approved_by} writes or commits the code and cannot approve a changed test)")
            return 1
        for name in moved:
            data["changes"].append({"task": args.task, "file": name, "from": known[name], "to": files[name],
                                    "reason": args.reason, "approved_by": args.approved_by})
            for task in data["tasks"].values():
                if name in task["files"]:
                    task["files"][name] = files[name]
    data["tasks"].setdefault(args.task, {"files": {}})["files"].update(files)
    os.makedirs(args.spec_dir, exist_ok=True)
    with open(lock_path(args.spec_dir), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    changed = f", {len(moved)} changed with approval" if moved else ""
    print(f"tests locked: {args.task} holds {len(files)} file(s) in {lock_path(args.spec_dir)}{changed}")
    return 0


def verify_lock(args):
    """Compare every locked file with the working tree or a commit; exit 1 when any differs."""
    dropped = dropped_from_lock(args.spec_dir)
    if dropped:
        print(f"tests locked: THE LOCK WAS CHANGED BY HAND ({len(dropped)} entr{'y' if len(dropped) == 1 else 'ies'})")
        for entry in dropped:
            print(f"- {entry}")
        return 1
    if not os.path.exists(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    count, changed = lock_differences(args.repo, args.spec_dir, args.head)
    where = args.head or "the working tree"
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} locked file(s) differ in {where})")
        for name in changed:
            print(f"- {name}")
        return 1
    print(f"tests locked: ok ({count} locked file(s) unchanged in {where})")
    return 0


def main(argv=None):
    """Run record, check, lock or verify-lock; exit 0 when unchanged, 1 when changed, 2 when it could not check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="full path: record the handed-over test files before the code is written")
    rec.add_argument("--manifest", required=True, help="where to write the manifest, under .run/handoff/T[nn]/")
    rec.add_argument("files", nargs="*", help="the test files (default: everything changed since HEAD)")
    rec.set_defaults(run=record)
    chk = commands.add_parser("check", help="compare the test files with the manifest or the tests commit")
    source = chk.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", help="full path: the manifest 'record' wrote")
    source.add_argument("--commit", help="small path: the '[nnn] T[nn] tests: ...' commit")
    chk.add_argument("--head", help="with --commit: compare this commit instead of the working tree")
    chk.set_defaults(run=check)
    lck = commands.add_parser("lock", help="add a task's tests to the lock kept in the spec folder until the merge")
    lck.add_argument("spec_dir", help="the spec folder in the specs repo")
    lck.add_argument("--task", required=True, help="task ID, for example T01")
    lck.add_argument("--commit", help="small path: the tests commit whose files are locked")
    lck.add_argument("--manifest", help="full path: the hand-over manifest 'record' wrote")
    lck.add_argument("--also", nargs="+", default=[], metavar="PATH",
                     help="more files to lock: fixtures the tests read, the test runner's configuration")
    lck.add_argument("--reason", help="why an already locked file has new content")
    lck.add_argument("--approved-by", help="the agent that approved it; not one that writes the code")
    lck.set_defaults(run=lock)
    ver = commands.add_parser("verify-lock", help="compare every locked file with the working tree or a commit")
    ver.add_argument("spec_dir", help="the spec folder in the specs repo")
    ver.add_argument("--head", help="compare this commit instead of the working tree")
    ver.set_defaults(run=verify_lock)
    for sub in (rec, chk, lck, ver):
        sub.add_argument("--repo", default=".", help="the repository (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
