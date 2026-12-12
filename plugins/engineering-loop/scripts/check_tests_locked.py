"""Record test files, lock them in the spec folder, and check the lock until the merge."""
import argparse
import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata

import loop_paths
from loop_md import (console_replace, git, is_build_output, read_text, stop, tracked_at, unborn_index, untracked,
                     write_atomic)

LOCK = "tests-lock.json"
ITEM = "item.json"
PROJECT = "project"
STATUS = "status.json"
REPAIR_NAME = re.compile(r"^repair-[1-9][0-9]*\Z")
CODE_WRITERS = ("implementer", "builder", "orchestrator", "testauthor")
APPROVERS = ("revieweragent", "securityrevieweragent", "verifieragent")
MAX_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT = 120
HISTORY_SECONDS = 120
HISTORY_BYTES = 128 * 1024 * 1024
BLOB_BATCH = 50
BLOB_MODES = ("100644", "100755", "120000")
UNREADABLE = "the specs history could not be read in full"
LOCK_UNREADABLE = "this spec's lock history holds a version that cannot be read"
REGULAR_MODES = ("100644", "100755")
SHA256 = re.compile(r"[0-9a-f]{64}")
FULL_SHA = re.compile(r"[0-9a-f]{40}")
LOCK_LABEL = "tests lock"  # the label of the snapshot 'lock' takes in folder mode: where a lock's history starts
CHANGE_FIELDS = {"task", "file", "from", "to", "reason", "approved_by"}
DROP_FIELDS = CHANGE_FIELDS - {"to"} | {"dropped"}
DIFFERS, NOT_REGULAR = "differs from the tests lock", "is no longer a regular file"


def present(repo, name):
    """Say whether anything, a link included, is at a path of the working tree."""
    return os.path.lexists(os.path.join(repo, name))


def regular_in_tree(repo, name):
    """Say whether a path is a regular file in the working tree, with no symbolic link along the way."""
    parts = name.split("/")
    try:
        for count in range(1, len(parts) + 1):
            info = os.lstat(os.path.join(repo, *parts[:count]))
            if stat.S_ISLNK(info.st_mode) or (count < len(parts) and not stat.S_ISDIR(info.st_mode)):
                return False
        return stat.S_ISREG(info.st_mode)
    except OSError:
        return False


def raw_digest(repo, name):
    """Return the sha256 of a file's bytes as they are on disk, or None when it cannot be read."""
    try:
        with open(os.path.join(repo, name), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def git_run(repo, args, flags=(), **options):
    """Run git on a repo through the one hardened runner (loop_paths.run_in): in a specs repo no hook, no program and a
    cleaned environment. A specs repo whose config or hooks are refused is an unreadable one (HistoryUnreadable)."""
    options.setdefault("timeout", GIT_TIMEOUT)
    try:
        return loop_paths.run_in(repo, args, flags=flags, capture_output=True, check=False, **options)
    except loop_paths.NotSet as error:
        raise HistoryUnreadable(str(error)) from error


def stored_bytes(repo, names):
    """Return {name: the bytes git would store for it}, through git's clean filters and line-ending rules.

    Git writes the filtered blobs into a throwaway object folder, never the repository's own; {} when git cannot.
    """
    if not names or any("\n" in name or "\r" in name for name in names):
        return {}
    with tempfile.TemporaryDirectory() as objects:
        scratch = {"GIT_OBJECT_DIRECTORY": objects}
        try:
            hashed = git_run(repo, ["hash-object", "-w", "--stdin-paths"], extra=scratch,
                             input="\n".join(names).encode("utf-8", "surrogateescape") + b"\n")
            ids = hashed.stdout.decode().split()
            if hashed.returncode != 0 or len(ids) != len(names):
                return {}
            read = git_run(repo, ["cat-file", "--batch"], extra=scratch, input="\n".join(ids).encode() + b"\n")
        except (OSError, subprocess.TimeoutExpired, HistoryUnreadable):
            return {}
    if read.returncode != 0:
        return {}
    found, at = {}, 0
    for name in names:
        end = read.stdout.find(b"\n", at)
        fields = read.stdout[at:end].split()
        if end < 0 or len(fields) != 3 or fields[1] != b"blob":
            return {}
        size = int(fields[2])
        found[name] = read.stdout[end + 1:end + 1 + size]
        at = end + size + 2
    return found


def digests(repo, names, raw=False):
    """Return {name: sha256 of the bytes git would commit for it, or None when absent or not a regular file}.

    With raw (folder mode, no git) the hash is of the bytes on disk, and a regular file that cannot be read is None.
    """
    names = list(dict.fromkeys(names))
    found = {name: None for name in names}
    regular = [name for name in names if regular_in_tree(repo, name)]
    if raw:
        return {**found, **{name: raw_digest(repo, name) for name in regular}}
    stored = stored_bytes(repo, regular)
    for name in regular:
        found[name] = hashlib.sha256(stored[name]).hexdigest() if name in stored else raw_digest(repo, name)
    return found


def digest(repo, name):
    """Return the sha256 of a regular file as git would commit it, or None when absent or not a regular file."""
    return digests(repo, [name])[name]


def handed_over(repo):
    """Return (files changed or added in the working tree since HEAD, build-output files left out)."""
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files.update(untracked(repo, build_output=True))
    held = tracked_at(repo)
    kept = {name for name in files if not is_build_output(name, tracked=held)}
    return sorted(kept), len(files) - len(kept)


def refuse_build_output(names, where, repo=None):
    """Refuse files named explicitly that are build output; return the exit code, or None when none is.

    A path is tracked only when a commit says so: in a repo with no commit yet a staged build/ file is still build
    output.
    """
    held = tracked_at(repo, committed=True) if repo else ()
    found = [name for name in names if is_build_output(name, tracked=held)]
    if not found:
        return None
    print(f"tests locked: REFUSED ({len(found)} file(s) named in {where} are build output, never test files)")
    for name in found:
        print(f"- {name}")
    return 1


def record(args):
    """Write the manifest of the handed-over test files and their hashes."""
    raw = bool(args.folder)
    if raw:
        folder_setup(args)
    if raw and not args.files:
        raise loop_paths.CannotCheck("name the test files: folder mode has no HEAD to say which changed")
    refused = refuse_build_output(args.files, "the command", None if raw else args.repo)
    if refused:
        return refused
    skipped = 0
    files = args.files
    if not files:
        files, skipped = handed_over(args.repo)
    hashes = digests(args.repo, files, raw)
    absent = [name for name, value in hashes.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if not hashes:
        stop("no test files to record: the working tree has no changes since HEAD")
    os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
    write_atomic(args.manifest, json.dumps({"files": hashes}, indent=2, sort_keys=True) + "\n")
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    print(f"tests locked: recorded {len(hashes)} file(s) in {args.manifest}{left_out}")
    return 0


def split_of(spec_dir):
    """Return the layout-2 split folder a folder is or is in (it holds split.md), None for a layout-1 spec folder."""
    spec = os.path.abspath(spec_dir)
    here = os.path.isfile(os.path.join(spec, loop_paths.SPLIT_FILE))
    above = os.path.isfile(os.path.join(os.path.dirname(spec), loop_paths.SPLIT_FILE))
    if here and above:
        stop(f"{spec} holds {loop_paths.SPLIT_FILE} and is inside a split: it is not clear which is the split")
    return spec if here else os.path.dirname(spec) if above else None


def feature_of(spec_dir):
    """Return the feature (or repair item) name of a folder inside a split, None outside one; stop on a bad name."""
    split = split_of(spec_dir)
    if split is None or split == os.path.abspath(spec_dir):
        return None
    name = os.path.basename(os.path.abspath(spec_dir))
    if not (loop_paths.FEATURE_NAME.match(name) or REPAIR_NAME.match(name)):
        stop(f"{spec_dir} is in a split but is named {name!r}, which is neither a feature name nor repair-N")
    return name


def lock_path(spec_dir):
    """Return the path of the kept tests lock in a spec folder."""
    return os.path.join(spec_dir, LOCK)


class InvalidLock(ValueError):
    """A tests lock is not exactly what 'lock' writes."""


def unique_keys(pairs):
    """Return the object a JSON object reads as; InvalidLock when a key is there twice."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise InvalidLock("a key is there twice")
    return found


def plain_path(name):
    """Say whether a locked path is a plain relative path: no absolute, drive, '.', '..' or empty part, no control."""
    return (isinstance(name, str) and "\\" not in name and not re.match(r"[A-Za-z]:", name)
            and not any(part in ("", ".", "..") for part in name.split("/"))
            and not any(ord(char) < 32 or ord(char) == 127 for char in name))


def valid_change(change):
    """Say whether a change entry is exactly what 'lock' writes: a changed file, or a dropped one with dropped true."""
    if not isinstance(change, dict):
        return False
    dropped = change.get("dropped")
    if set(change) == DROP_FIELDS:
        return dropped is True and all(isinstance(value, str) for key, value in change.items() if key != "dropped")
    return set(change) == CHANGE_FIELDS and all(isinstance(value, str) for value in change.values())


def chain_broken(tasks, changes):
    """Return the files whose changes do not chain: each 'from' is the hash before it, the last 'to' is held now."""
    expected, broken = {}, []
    for change in changes:
        name = change["file"]
        if expected.get(name) not in (None, change["from"]):
            broken.append(name)
        expected[name] = change.get("to")
    for name, value in expected.items():
        held = {task["files"][name] for task in tasks.values() if name in task.get("files", {})}
        if value is not None and held and held != {value}:
            broken.append(name)
    return sorted(set(broken))


def parse_lock(content):
    """Return the one reading of a tests lock, {'tasks': {task: {'files': {path: sha256}}}, 'changes': [...]}."""
    try:
        data = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content,
                          object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as error:
        raise InvalidLock("not JSON this reader accepts") from error
    changes = data.get("changes", []) if isinstance(data, dict) else None
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if (not isinstance(tasks, dict) or not set(data) <= {"tasks", "changes"} or not isinstance(changes, list)
            or not all(valid_change(change) for change in changes)):
        raise InvalidLock("the top level is not a lock")
    for held in tasks.values():
        files = held.get("files") if isinstance(held, dict) and set(held) == {"files"} else None
        if not isinstance(files, dict) or not all(
                plain_path(name) and isinstance(value, str) and SHA256.fullmatch(value)
                for name, value in files.items()):
            raise InvalidLock("a task does not hold a files object of path and sha256")
    if chain_broken(tasks, changes):
        raise InvalidLock("the changes do not chain from the first locked hash to the one held now")
    return {"tasks": tasks, "changes": changes}


def parse_manifest(content):
    """Return {path: sha256} from a hand-over manifest, exactly what 'record' writes; InvalidLock when it is not."""
    try:
        data = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content,
                          object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as error:
        raise InvalidLock("not JSON this reader accepts") from error
    files = data.get("files") if isinstance(data, dict) and set(data) == {"files"} else None
    if not isinstance(files, dict) or not all(
            plain_path(name) and isinstance(value, str) and SHA256.fullmatch(value) for name, value in files.items()):
        raise InvalidLock("the top level is not a manifest")
    return files


def load_manifest(path):
    """Return {path: sha256} from a manifest file, or stop with one line when it is not a manifest 'record' wrote."""
    try:
        return parse_manifest(read_text(path))
    except (InvalidLock, UnicodeDecodeError):
        stop(f"{path} is not a manifest written by 'record'")


def load_lock(spec_dir):
    """Return the tests lock of a spec folder, empty when it has none; stop when the file is not a lock."""
    path = lock_path(spec_dir)
    if not os.path.exists(path):
        return {"tasks": {}, "changes": []}
    try:
        return parse_lock(read_text(path))
    except (InvalidLock, UnicodeDecodeError):
        stop(f"{path} is not a tests lock written by 'lock'")


def locked_files(data):
    """Return {file: sha256} over every task in the lock."""
    files = {}
    for task in data["tasks"].values():
        files.update(task["files"])
    return files


def mode_and_blob_at(repo, revision, name):
    """Return (git mode, blob id) of a path at a commit, or (None, None) when that commit does not have it."""
    result = git_run(repo, ["ls-tree", "-z", "--end-of-options", revision, "--", name], flags=["--literal-pathspecs"])
    fields = result.stdout.split(b"\0")[0].partition(b"\t")[0].split()
    if result.returncode != 0 or len(fields) != 3:
        return None, None
    return fields[0].decode(), fields[2].decode()


def digest_at(repo, revision, name):
    """Return the sha256 of a regular file as it is at a commit, or None when it has none there (a link is none)."""
    mode, blob = mode_and_blob_at(repo, revision, name)
    if mode not in REGULAR_MODES:
        return None
    result = git_run(repo, ["cat-file", "blob", blob])
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None


def lock_problems(repo, spec_dir, head=None, raw=False):
    """Return (locked file count, {file: why} for locked files that differ or are no longer regular files).

    With raw (folder mode) a locked regular file that cannot be read is a refusal to check (CannotCheck), never clean.
    """
    files = locked_files(load_lock(spec_dir))
    found = {}
    current = {} if head else digests(repo, files, raw)
    for name, value in files.items():
        now = digest_at(repo, head, name) if head else current[name]
        if raw and now is None and regular_in_tree(repo, name):
            raise loop_paths.CannotCheck(f"{name} is a regular file that cannot be read, so it was not checked")
        if now is None:
            found[name] = NOT_REGULAR
        elif now != value:
            found[name] = DIFFERS
    return len(files), found


def approver(name):
    """Say whether a name is an allowed approver: a reviewing agent kind or 'person:<name>', never a code writer."""
    text = unicodedata.normalize("NFKC", name).strip().lower()
    if text.startswith("person:"):
        who = re.sub(r"[^a-z0-9]", "", text[len("person:"):])
        for role in (who, who[3:] if who.startswith("the") else who):
            if role.removesuffix("agent") in CODE_WRITERS:
                return False
        return bool(who)
    return re.sub(r"[^a-z0-9]", "", text.rsplit(":", 1)[-1]) in APPROVERS


class HistoryUnreadable(Exception):
    """The specs history could not be read in full: out of time, a blob over 2 MB, too much data, or git failed."""


def spec_key(folder):
    """Return the spec number (the NNN- prefix, as an int) of a folder name, or the whole name when it has none."""
    found = re.match(r"(\d+)-", folder)
    return int(found.group(1)) if found else folder


class History:
    """Every blob that was ever at project/**/tests-lock.json or item.json in a commit reachable from HEAD."""

    def __init__(self, root, project, layout2=False):
        """Read the history of one project folder completely; a layout-2 history keys each lock by its folder."""
        self.deadline = time.monotonic() + HISTORY_SECONDS
        self.root, self.used, self.layout2 = root, 0, layout2
        self.locks, self.unreadable = [], []
        self.item_order, self.item_text = [], {}
        self.shallow = self.run("rev-parse", "--is-shallow-repository").decode().strip() == "true"
        self.read(self.listing(project))

    def run(self, *args, data=None):
        """Run git in the specs checkout within what is left of the budget; HistoryUnreadable when it cannot."""
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise HistoryUnreadable(UNREADABLE)
        try:
            done = git_run(self.root, args, flags=["-c", "core.quotepath=off", "--literal-pathspecs"], input=data,
                           timeout=left)
        except (subprocess.TimeoutExpired, OSError) as error:
            raise HistoryUnreadable(UNREADABLE) from error
        if done.returncode != 0:
            raise HistoryUnreadable(UNREADABLE)
        return done.stdout

    def listing(self, project):
        """Return {blob: [path, ...]} for every blob any commit, merges and renames included, put at a wanted path."""
        prefix = re.escape(project) + "/" if project else ""
        wanted = re.compile(prefix + r"(?:.*/)?(?:tests-lock|item)\.json")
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
                if path.rsplit("/", 1)[-1] == ITEM:
                    self.item_order.append((blob, path))
        return found

    def read(self, listing):
        """Read each listed blob once: every lock version into self.locks."""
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
                self.take(listing[blob], data[end + 1:end + 1 + size], blob)
                at = end + 1 + size + 1

    def take(self, paths, content, blob=None):
        """Keep the lock a blob holds under the spec number of each path it was at; note it when it is not a lock."""
        for path in paths:
            if path.rsplit("/", 1)[-1] == ITEM:
                self.item_text[blob] = content
                continue
            key = self.path_key(path)
            try:
                self.locks.append((key, {"tasks": parse_lock(content)["tasks"]}))
            except InvalidLock:
                self.unreadable.append(key)

    def path_key(self, path):
        """Return what a committed file's folder is known by: the spec number, or in layout 2 the whole folder path.

        A feature may be named 2-factor, and a split and a feature may share a name, so a layout-2 key is never a
        number or a bare name.
        """
        if self.layout2:
            return path.rsplit("/", 1)[0] if "/" in path else ""
        return spec_key(path.rsplit("/", 2)[-2] if path.count("/") else "")

    def is_key(self, found, folder):
        """Say whether a stored key is the one of a folder: given as a path in layout 2, or as its bare name."""
        if not self.layout2:
            return found == spec_key(os.path.basename(os.path.abspath(folder)))
        if os.path.isabs(folder) or re.search(r"[\\/]", folder):  # a path, whatever it is relative to: resolved
            return found == os.path.relpath(os.path.realpath(folder), self.root).replace(os.sep, "/")
        return found.rsplit("/", 1)[-1] == folder  # a bare name: every folder of that name, so a doubt is a refusal

    def unreadable_in(self, folder):
        """Say whether any historical version of this spec's lock could not be read."""
        return any(self.is_key(found, folder) for found in self.unreadable)

    def items_of(self, folder):
        """Return the text of every distinct committed version of the spec's item.json, first committed first."""
        blobs = []
        for blob, path in reversed(self.item_order):
            if self.is_key(self.path_key(path), folder) and blob not in blobs:
                blobs.append(blob)
        return [self.item_text[blob] for blob in blobs]

    def locks_of(self, folder):
        """Return the lock of every historical version in the folder (layout 1: any with its spec number)."""
        return [data for found, data in self.locks if self.is_key(found, folder)]


def history_of(spec_dir):
    """Return the History of the project folder a spec folder is in; None when it is in no git repository."""
    folder = os.path.dirname(os.path.abspath(spec_dir))
    if not os.path.isdir(folder):
        return None
    try:
        top = git_run(folder, ["rev-parse", "--show-toplevel"], text=True, encoding="utf-8", errors="surrogateescape")
    except subprocess.TimeoutExpired as error:
        raise HistoryUnreadable(UNREADABLE) from error
    if top.returncode != 0:
        return None
    root = os.path.realpath(top.stdout.strip())
    project = os.path.relpath(os.path.realpath(folder), root).replace(os.sep, "/")
    return History(root, "" if project == "." else project, split_of(spec_dir) is not None)


def history_for(spec_dir, history=None):
    """Return the given History, or read the one of the spec folder's project; None when it is in no git repository."""
    if history is None:
        try:
            history = history_of(spec_dir)
        except HistoryUnreadable as error:
            stop(str(error))
    return history


def committed_locks(spec_dir, history=None):
    """Return the lock as it was in every committed version at any path with this spec number, newest first."""
    history = history_for(spec_dir, history)
    return [] if history is None else history.locks_of(os.path.realpath(spec_dir))


def entries_of(locks):
    """Return every (task, file) any of the lock versions held."""
    return {(task, name) for data in locks for task, held in data["tasks"].items() for name in held["files"]}


def approved_changes(data):
    """Return the (file, new hash) pairs the lock's own change record says a person approved."""
    return {
        (change["file"], change["to"])
        for change in data["changes"]
        if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"])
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


def starts_elsewhere(change, first, known=()):
    """Say whether a change starts from a hash other than the first one committed, bar a project correction.

    A correction of an earlier item's test is first locked at its new hash; its `from` is then one the project held.
    """
    return change["from"] != first and not (change.get("to") == first and change["from"] in known)


def project_hashes(spec_dir, names):
    """Return {file: hashes the project lock held, now or committed} for an item's spec folder; {} for a single run."""
    if not names or item_of(spec_dir) is None:
        return {}
    project = project_dir_of(spec_dir)
    data, _ = project_lock(project)
    versions = ([data] if data else []) + committed_locks(project)
    return {name: {files[name] for files in map(locked_files, versions) if name in files} for name in names}


def edited_in_lock(spec_dir, locks=None):
    """Return the locked files that have had a hash, now or in a committed lock, no approved change accounts for."""
    history = committed_locks(spec_dir) if locks is None else locks
    if not history or not os.path.exists(lock_path(spec_dir)):
        return []
    data = load_lock(spec_dir)
    approved = approved_changes(data)
    first, held = hashes_held(history, data)
    known = project_hashes(spec_dir, {change["file"] for change in data["changes"]})
    return [
        f"{name} has had another hash in the lock than the one first committed, with no approved change recorded"
        for name in sorted(held)
        if any(value != first[name] and (name, value) not in approved for value in held[name])
    ] + [
        f"{name} has a change recorded that starts from a hash the lock never held first"
        for name in sorted({change["file"] for change in data["changes"]})
        if name in first and starts_elsewhere(next(change for change in data["changes"] if change["file"] == name),
                                              first[name], known.get(name, ()))
    ]


def approved_drops(data, tracked=()):
    """Return the (task, file) entries the lock records as dropped with a reason and an approver, for build output."""
    return {
        (change["task"], change["file"])
        for change in data["changes"]
        if change.get("dropped") and change["reason"] and change["approved_by"]
        and approver(change["approved_by"])
        and is_build_output(change["file"], tracked=tracked)
    }


def dropped_from_lock(spec_dir, history=None, unreadable=True, repo=None, kept="committed in the specs repo"):
    """Return what the lock no longer holds that a committed version of it did, bar recorded and qualifying drops.

    `kept` says where the earlier versions were kept, for the message when the lock file is gone.
    """
    history = history_for(spec_dir, history)
    resolved = os.path.realpath(spec_dir)
    locks = [] if history is None else history.locks_of(resolved)
    was = entries_of(locks)
    cannot = [LOCK_UNREADABLE] if unreadable and history is not None and history.unreadable_in(resolved) else []
    if not was:
        return cannot
    if not os.path.exists(lock_path(spec_dir)):
        return cannot + [f"{lock_path(spec_dir)} was {kept} and is gone"]
    data = load_lock(spec_dir)
    allowed = approved_drops(data, tracked_at(repo) if repo else ())
    gone = [
        f"{task} no longer locks {name}"
        for task, name in sorted(was)
        if name not in data["tasks"].get(task, {}).get("files", {}) and (task, name) not in allowed
    ]
    return cannot + gone + edited_in_lock(spec_dir, locks)


def files_to_lock(args):
    """Return ({file: sha256}, build-output files skipped) for what lock names, or (None, exit code) to refuse."""
    files, loose, absent, skipped = {}, [], [], 0
    raw, where = bool(args.folder), None if args.folder else args.repo
    held = () if raw else tracked_at(args.repo)
    if args.commit:
        touched = git(args.repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root",
                      "--end-of-options", args.commit)
        skipped = sum(1 for name in touched if is_build_output(name, tracked=held))
        modes = {name: mode_and_blob_at(args.repo, args.commit, name)[0] for name in touched
                 if not is_build_output(name, tracked=held)}
        files.update({name: digest_at(args.repo, args.commit, name) for name, mode in modes.items()
                      if mode in REGULAR_MODES})
        loose += [name for name, mode in modes.items() if mode is not None and mode not in REGULAR_MODES]
        if not files and not loose:
            stop(f"commit {args.commit} holds no files to lock")
    if args.manifest:
        listed = load_manifest(args.manifest)
        refused = refuse_build_output(listed, args.manifest, where)
        if refused:
            return None, refused
        files.update(listed)
        now = digests(args.repo, listed, raw)
        loose += [name for name in listed if now[name] is None and present(args.repo, name)]
    refused = refuse_build_output(args.also, "--also", where)
    if refused:
        return None, refused
    extra = digests(args.repo, args.also, raw)
    absent += [name for name in extra if not present(args.repo, name)]
    loose += [name for name, value in extra.items() if value is None and present(args.repo, name)]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if loose:
        stop(f"not a regular file, so it cannot be locked: {', '.join(loose)}")
    files.update(extra)
    if not files and not args.drop:
        stop("nothing to lock: give --commit, --manifest, --also or --drop")
    unfit = [name for name in files if not plain_path(name)]
    if unfit:
        stop(f"not a plain relative path, so it cannot be locked: {', '.join(unfit)}")
    return files, skipped


def drop_entries(data, args):
    """Drop the named build-output entries from the task's files; return an exit code on refusal, else None."""
    if not (args.reason and args.approved_by):
        print("tests locked: REFUSED (--drop needs --reason and --approved-by)")
        return 1
    if not approver(args.approved_by):
        print(f"tests locked: REFUSED ({args.approved_by} cannot approve a drop: name reviewer-agent, "
              "security-reviewer-agent, verifier-agent or person:[name])")
        return 1
    held, real = data["tasks"].get(args.task, {}).get("files", {}), () if args.folder else tracked_at(args.repo)
    problems = [f"{name} is not locked by {args.task}" for name in args.drop if name not in held]
    problems += [f"{name} is not build output: only build output can be dropped, and a wrongly locked real file "
                 "needs a person" for name in args.drop if name in held and not is_build_output(name, tracked=real)]
    if problems:
        print(f"tests locked: REFUSED ({len(problems)} drop(s) not allowed)")
        for problem in problems:
            print(f"- {problem}")
        return 1
    for name in args.drop:
        data["changes"].append({"task": args.task, "file": name, "from": held.pop(name), "dropped": True,
                                "reason": args.reason, "approved_by": args.approved_by})
    return None


def names_a_person(name):
    """Say whether an --approved-by value names a person ('person:<name>'), read as approver() reads it."""
    return bool(name) and unicodedata.normalize("NFKC", name).strip().lower().startswith("person:")


def lock(args):
    """Add a task's test files to the kept lock; a changed locked file needs a reason and an independent approver."""
    import check_backlog

    if args.folder:
        folder_setup(args)
        folder_lock_path(args)
        folder_no_project(args)
        refuse_gone(args)
    signal = check_backlog.agent_signal()
    if signal and names_a_person(args.approved_by):
        print(f"tests locked: REFUSED ({args.approved_by} cannot approve from this shell: it names a person, and "
              f"the shell is an agent's ({signal} is set); a person runs lock in their own terminal, or name the "
              "reviewing agent)")
        return 1
    data = load_lock(args.spec_dir)
    if args.drop and not args.folder and unborn_index(args.repo) == set():
        stop("--drop has nothing to check against: the repo has no commit and nothing staged")
    if args.folder and args.commit:
        raise loop_paths.CannotCheck("--commit reads a git history and this folder has no git: use --manifest "
                                     "or --also")
    files, skipped = files_to_lock(args)
    if files is None:
        return skipped
    if args.drop:
        refused = drop_entries(data, args)
        if refused:
            return refused
    known = locked_files(data)
    if item_of(args.spec_dir):
        known = {**locked_files(load_lock(project_dir_of(args.spec_dir))), **known}
    moved = sorted(name for name, value in files.items() if name in known and known[name] != value)
    if moved:
        if not (args.reason and args.approved_by):
            print(f"tests locked: REFUSED ({len(moved)} file(s) are already locked with other content)")
            for name in moved:
                print(f"- {name}")
            print("A locked test changes only with --reason and --approved-by, "
                  "from an agent that did not write the code.")
            return 1
        if not approver(args.approved_by):
            print(f"tests locked: REFUSED ({args.approved_by} cannot approve a changed test: "
                  "name reviewer-agent, security-reviewer-agent, verifier-agent or person:[name])")
            return 1
        for name in moved:
            data["changes"].append({"task": args.task, "file": name, "from": known[name], "to": files[name],
                                    "reason": args.reason, "approved_by": args.approved_by})
            for task in data["tasks"].values():
                if name in task["files"]:
                    task["files"][name] = files[name]
    data["tasks"].setdefault(args.task, {"files": {}})["files"].update(files)
    try:
        parse_lock(json.dumps(data))
    except InvalidLock:
        stop("the lock would not be a tests lock: a file's hash is not a sha256")
    os.makedirs(args.spec_dir, exist_ok=True)
    write_atomic(lock_path(args.spec_dir), json.dumps(data, indent=2, sort_keys=True) + "\n")
    changed = f", {len(moved)} changed with approval" if moved else ""
    dropped = f", {len(args.drop)} dropped" if args.drop else ""
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    where = lock_path(args.spec_dir)
    print(f"tests locked: {args.task} holds {len(files)} file(s) in {where}{changed}{dropped}{left_out}")
    if args.folder:
        lock_snapshot(args)
    return 0


def verify_spec_lock(args):
    """Compare every file the spec folder's lock holds with the working tree or a commit; exit 1 when any differs."""
    if args.folder:
        dropped = dropped_from_lock(args.spec_dir, history=folder_history(args), repo=None,
                                    kept="in an earlier snapshot")
    else:
        dropped = dropped_from_lock(args.spec_dir, repo=args.repo)
    if dropped:
        print(f"tests locked: THE LOCK WAS CHANGED BY HAND ({len(dropped)} entr{'y' if len(dropped) == 1 else 'ies'})")
        for entry in dropped:
            print(f"- {entry}")
        return 1
    if not os.path.exists(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    count, changed = lock_problems(args.repo, args.spec_dir, args.head, bool(args.folder))
    where = args.head or ("the folder" if args.folder else "the working tree")
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} locked file(s) differ in {where})")
        for name, why in sorted(changed.items()):
            print(f"- {name}" + ("" if why == DIFFERS else f" {why}"))
        return 1
    print(f"tests locked: pass ({count} locked file(s) unchanged in {where})")
    return 0


def item_of(spec_dir):
    """Return the item of a spec folder, None for a single run; stop when it is not a valid one.

    In a layout-2 split of kind project the feature's folder name is its id (no item.json is read); a single split's
    features are single runs.
    """
    feature = feature_of(spec_dir)
    if feature is not None:
        try:
            kind = loop_paths.split_kind(split_of(spec_dir))
        except loop_paths.NotSet as error:
            stop(str(error))
        return {"item": feature, "feature": feature} if kind == "project" else None
    try:
        return loop_paths.read_item(spec_dir)
    except loop_paths.NotSet as error:
        stop(str(error))


def project_dir_of(spec_dir):
    """Return the folder holding the project lock: layout 1 the 'project' folder beside the spec, layout 2 the split."""
    split = split_of(spec_dir)
    if split is not None:
        if split == os.path.abspath(spec_dir):
            stop(f"{spec_dir} is a split, not a feature folder")
        return split
    return os.path.join(os.path.dirname(os.path.abspath(spec_dir)), PROJECT)


def project_lock(project_dir):
    """Return (the project lock, None), or (None, a finding line) when the file is not a tests lock."""
    path = lock_path(project_dir)
    if not os.path.exists(path):
        return {"tasks": {}, "changes": []}, None
    try:
        return parse_lock(read_text(path)), None
    except (InvalidLock, UnicodeDecodeError):
        return None, f"{path} is not a project tests lock written by 'project-add'"


def approved_corrections(project_dir):
    """Return {file: [(from, to)]} for the approved changes any spec folder's lock records."""
    found = {}
    folder = os.path.abspath(project_dir) if split_of(project_dir) else os.path.dirname(os.path.abspath(project_dir))
    for name in spec_names(project_dir):
        path = lock_path(os.path.join(folder, name))
        try:
            data = parse_lock(read_text(path)) if os.path.exists(path) else None
        except (InvalidLock, UnicodeDecodeError):
            continue
        for change in data["changes"] if data else []:
            if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"]):
                found.setdefault(change["file"], []).append((change["from"], change["to"]))
    return found


def spec_names(project_dir):
    """Return the names of the folders whose own lock a project lock may take corrections from, in order.

    Layout 1: the numbered spec folders beside project/. Layout 2: the folders of the split itself (features and
    repair items); another split's are never read.
    """
    if split_of(project_dir):
        names = sorted(name for name in os.listdir(project_dir) if not name.startswith(".")
                       and os.path.isdir(os.path.join(project_dir, name)) and name not in loop_paths.RESERVED)
        bad = [name for name in names if os.path.islink(os.path.join(project_dir, name))
               or not (loop_paths.FEATURE_NAME.match(name) or REPAIR_NAME.match(name))]
        if bad:
            stop(f"{project_dir} holds {', '.join(bad)}: neither a feature name nor repair-N, so it is not read")
        return names
    return [name for _, name in loop_paths.numbered(os.path.dirname(os.path.abspath(project_dir)))]


def accepted_hashes(held, corrections):
    """Return the hashes a project-locked file may have: the one held, and what approved corrections lead to."""
    accepted = {held}
    while True:
        more = {end for start, end in corrections if start in accepted} - accepted
        if not more:
            return accepted
        accepted |= more


class UnreadableLock(Exception):
    """A tests lock is committed but is not one 'lock' writes, or git could not say whether one is."""


class GitFailed(UnreadableLock):
    """Git failed while reading a committed tests lock, so whether there is one is not known."""


def committed_lock_bytes(folder, spec):
    """Return the committed bytes of a spec folder's tests lock (see read_committed_lock); GitFailed when git cannot."""
    try:
        return read_committed_lock(folder, spec)
    except HistoryUnreadable as error:  # a specs repo whose config or hooks are refused
        raise GitFailed(str(error)) from error


def read_committed_lock(folder, spec):
    """Return the bytes of a spec folder's tests lock as committed in the specs repo's HEAD, None when there is none.

    No repository, no commit yet and no such file read as none; a git that fails any other way raises GitFailed, so a
    failure is never read as "no committed lock".
    """
    top = git_run(folder, ["rev-parse", "--show-toplevel"], text=True, encoding="utf-8", errors="replace")
    if top.returncode != 0:
        return None
    root = os.path.realpath(top.stdout.strip())
    relative = os.path.relpath(os.path.join(os.path.realpath(folder), spec, LOCK), root).replace(os.sep, "/")
    head = git_run(root, ["rev-parse", "--verify", "--quiet", "HEAD"])
    if head.returncode != 0:
        if head.stdout or head.stderr:
            raise GitFailed(f"git could not read HEAD of {root}")
        return None  # --quiet: nothing printed and exit 1 is a repository with no commit
    tree = git_run(root, ["ls-tree", "-z", "HEAD", "--", relative])
    if tree.returncode != 0:
        raise GitFailed(f"git could not list {relative} at HEAD of {root}")
    if not tree.stdout:
        return None
    shown = git_run(root, ["show", f"HEAD:{relative}"])
    if shown.returncode != 0:
        raise GitFailed(f"git could not read {relative} at HEAD of {root}")
    return shown.stdout


def committed_lock(folder, spec, strict=False):
    """Return the tests lock of a spec folder as committed in the specs repo's HEAD, None when there is none.

    With strict, a committed lock that does not parse raises UnreadableLock instead of reading as none.
    """
    content = committed_lock_bytes(folder, spec)
    try:
        return parse_lock(content) if content is not None else None
    except InvalidLock as error:
        if strict:
            raise UnreadableLock(str(error)) from error
        return None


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


def driver_entries(project_dir):
    """Return {item: entry} from the project's status.json as the driver wrote it, {} when it has none or is not one."""
    path = os.path.join(project_dir, STATUS)
    try:
        items = json.loads(read_text(path)).get("items") if os.path.exists(path) else None
    except (OSError, ValueError, AttributeError, UnicodeDecodeError):
        return {}
    return {name: entry for name, entry in items.items() if isinstance(entry, dict)} if isinstance(items, dict) else {}


def item_merged(repo, head, entry, name, files):
    """Say whether an earlier item is merged into head: status.json says merged, or a test it locked reached head.

    A locked hash the file already had at the commit the driver recorded as the item's start (its base) was there
    before the item, so reaching head says nothing about the item: only the hashes new since then count.
    """
    if entry.get("state") == "merged" and entry.get("spec") == name:
        return True
    base = entry.get("base")
    if isinstance(base, str) and re.fullmatch(r"[0-9a-f]{40}", base):
        files = {path: value for path, value in files.items() if digest_at(repo, base, path) != value}
    return bool(files) and reached(repo, head, files)


def earlier_items(project_dir, before):
    """Return [(spec folder name, item id)] of the items counted as earlier than `before`.

    Layout 1: the numbered spec folders below the number before, with an item.json. Layout 2 has no order, so `before`
    is the feature being checked and every other folder of the split counts: one of them that is not merged yet has
    no test in head, so it is not a finding.
    """
    folder = os.path.abspath(project_dir)
    if split_of(project_dir):
        return [(name, name) for name in spec_names(project_dir) if name != before]
    folder = os.path.dirname(folder)
    found = []
    for number, name in loop_paths.numbered(folder):
        spec = os.path.join(folder, name)
        if number < before and os.path.exists(os.path.join(spec, ITEM)):
            found.append((name, loop_paths.read_item(spec)["item"]))
    return found


def unlocked_merged_items(repo, project_dir, head, before):
    """Return finding lines for earlier items that are merged into head but whose tests are not in the project lock."""
    folder = os.path.abspath(project_dir)
    folder = folder if split_of(project_dir) else os.path.dirname(folder)
    data, found, entries = project_lock(project_dir)[0], [], driver_entries(project_dir)
    for name, item_id in earlier_items(project_dir, before):
        try:
            kept = committed_lock(folder, name, strict=True)
        except UnreadableLock:
            found.append(f"{item_id} ({name}) has a committed tests lock that cannot be read, so whether its "
                         "tests reached this head cannot be told; a person restores it")
            continue
        if not kept or not item_merged(repo, head, entries.get(item_id) or {}, name, locked_files(kept)):
            continue
        for task, body in sorted(kept["tasks"].items()):
            held = data["tasks"].get(f"{item_id}:{task}", {}).get("files", {}) if data else {}
            if any(file not in held for file in body["files"]):
                found.append(f"{item_id} ({name}) is merged but its tests are not in the project lock: "
                             f"run project-add {name}")
                break
    return found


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


def project_lock_problems(repo, project_dir, head=None, before=None):
    """Return the finding lines for earlier items' locked tests that differ in the working tree or at head.

    A locked test that is absent is not a finding while every item that locked it is merged at a commit this state
    does not hold yet (a feature cut before that item merged, catching up) and no commit this state reaches ever held
    it: see not_yet_here. That history is read once for all the absent files, in full, or the absence is a finding.
    """
    data, bad = project_lock(project_dir)
    if bad:
        return [bad]
    try:
        history = history_of(project_dir)
    except HistoryUnreadable as error:
        return [str(error)]
    found = dropped_from_lock(project_dir, history=history, repo=repo)
    files, corrections = locked_files(data), approved_corrections(project_dir)
    current = {} if head else digests(repo, files)
    owners, entries = {}, driver_entries(project_dir)
    for key, body in data["tasks"].items():
        for name, value in body["files"].items():
            owners.setdefault(name, []).append((key.split(":", 1)[0], value))
    nows = {name: digest_at(repo, head, name) if head else current[name] for name in sorted(files)}
    excused = excused_absences(repo, head, [name for name, now in nows.items() if now is None], owners, entries)
    for name, value in sorted(files.items()):
        if nows[name] is None:
            if name not in excused:
                found.append(f"{name} is no longer a regular file, and an earlier item locked it in the project lock")
        elif nows[name] not in accepted_hashes(value, corrections.get(name, [])):
            found.append(f"{name} differs from the project tests lock: an earlier item locked it, and no approved "
                         "correction records the change")
    try:
        return found + (unlocked_merged_items(repo, project_dir, head, before) if before else [])
    except HistoryUnreadable as error:
        return found + [f"{error}, so whether an earlier item's tests reached this head cannot be told"]


def excused_absences(repo, head, absent, owners, entries):
    """Return the absent locked files that are "not yet here" (see not_yet_here) and that no reachable commit held."""
    tips = tips_of(repo, head) if absent else None
    cache = {}
    maybe = [name for name in absent if not_yet_here(repo, tips, owners.get(name, []), entries, cache)]
    try:
        held = held_content(repo, tips, {name: {value for _, value in owners[name]} for name in maybe})
    except HistoryUnreadable:
        return set()
    return set(maybe) - held


def verify_lock(args):
    """Verify the spec folder's lock and, for an item of a project, the project lock; exit 1 when any differs."""
    if args.folder:
        folder_setup(args)
        folder_no_project(args)
        if args.head:
            raise loop_paths.CannotCheck("--head names a git commit and this folder has no git: the folder is "
                                         "checked as it is now")
        return verify_spec_lock(args)
    code = verify_spec_lock(args)
    if item_of(args.spec_dir) is None:
        return code
    project_dir, where = project_dir_of(args.spec_dir), args.head or "the working tree"
    number = loop_paths.SPEC_FOLDER.match(os.path.basename(os.path.abspath(args.spec_dir)))
    before = feature_of(args.spec_dir) or (int(number.group(1)) if number else None)
    found = project_lock_problems(args.repo, project_dir, args.head, before)
    if found:
        print(f"tests locked: PROJECT LOCK CHANGED ({len(found)} problem(s) with tests of earlier items in {where})")
        for line in found:
            print(f"- {line}")
        return 1
    count = len(locked_files(project_lock(project_dir)[0]))
    print(f"tests locked: pass ({count} project-locked file(s) unchanged in {where})")
    return code


def merge_item(project, item_id, spec_lock):
    """Copy an item's lock entries into the project lock; return (entries added, refusal lines)."""
    approved = {}
    for change in spec_lock["changes"]:
        if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"]):
            approved[(change["file"], change["to"])] = change
    added, refused, held = 0, [], locked_files(project)
    for task, body in sorted(spec_lock["tasks"].items()):
        mine = project["tasks"].setdefault(f"{item_id}:{task}", {"files": {}})["files"]
        for name, value in sorted(body["files"].items()):
            if mine.get(name) == value:
                continue
            old, hops = held.get(name), []
            at = value
            while old not in (None, at) and (name, at) in approved and len(hops) <= len(spec_lock["changes"]):
                hops.insert(0, approved[(name, at)])
                at = approved[(name, at)]["from"]
            if old not in (None, value) and at != old:
                refused.append(f"{item_id} {name}: locked by an earlier item with other content, and no approved "
                               "change in the item's lock leads from it")
                continue
            for hop in hops:
                project["changes"].append({"task": f"{item_id}:{task}", "file": name, "from": hop["from"],
                                           "to": hop["to"], "reason": hop["reason"], "approved_by": hop["approved_by"]})
                for other in project["tasks"].values():
                    if name in other["files"]:
                        other["files"][name] = hop["to"]
            mine[name] = value
            held[name] = value
            added += 1
    return added, refused


def save_project_lock(project_dir, project):
    """Write the project lock after checking it is still a tests lock."""
    try:
        parse_lock(json.dumps(project))
    except InvalidLock:
        stop("the project lock would not be a tests lock: a correction does not chain")
    os.makedirs(project_dir, exist_ok=True)
    write_atomic(lock_path(project_dir), json.dumps(project, indent=2, sort_keys=True) + "\n")


@contextlib.contextmanager
def record_lock(project_dir):
    """Hold the record lock while a split's project lock is read, merged and written, so two features add in turn.

    Layout 1 has one driver per project and takes none. The lock file sits in the project folder, outside every
    split's approved files.
    """
    if split_of(project_dir) is None:
        yield
        return
    with loop_paths.exclusive(os.path.dirname(os.path.abspath(project_dir)), "the project tests lock"):
        yield


def project_add(args):
    """Copy a merged item's lock entries into the project lock; a no-op when they are all there already."""
    item = item_of(args.spec_dir)
    if item is None:
        stop(f"{args.spec_dir} has no {ITEM}: only an item of a project is added to the project lock")
    if not os.path.exists(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    project_dir = project_dir_of(args.spec_dir)
    with record_lock(project_dir):
        project = load_lock(project_dir)
        added, refused = merge_item(project, item["item"], load_lock(args.spec_dir))
        if added and not refused:
            save_project_lock(project_dir, project)
    if refused:
        print(f"project tests locked: REFUSED ({len(refused)} file(s) of {item['item']} cannot be added)")
        for line in refused:
            print(f"- {line}")
        return 1
    if added:
        print(f"project tests locked: {item['item']} adds {added} entr{'y' if added == 1 else 'ies'} to "
              f"{lock_path(project_dir)}")
    else:
        print(f"project tests locked: {item['item']} already held, nothing added")
    return 0


def merged_specs(project_dir):
    """Return [(spec number, spec folder, item id)] for each item status.json says is merged, in spec order."""
    path = os.path.join(project_dir, STATUS)
    try:
        items = json.loads(read_text(path)).get("items", {}) if os.path.exists(path) else {}
    except (ValueError, AttributeError):
        stop(f"{path} is not a status.json")
    layout2 = split_of(project_dir) is not None
    folder, found = os.path.abspath(project_dir), []
    folder = folder if layout2 else os.path.dirname(folder)
    for item_id, entry in sorted(items.items()):
        name = entry.get("spec") if isinstance(entry, dict) and entry.get("state") == "merged" else None
        if not isinstance(name, str) or os.path.basename(name) != name:
            continue
        number = loop_paths.SPEC_FOLDER.match(name)
        if not layout2 and not number:
            continue
        spec = os.path.join(folder, name)
        if layout2 and not os.path.isdir(spec):
            continue
        if (item_of(spec) or {}).get("item") == item_id:
            found.append((0 if layout2 else int(number.group(1)), spec, item_id))
    return sorted(found)


def project_sync(args):
    """Add the lock entries of every merged item the project lock is missing; a no-op the second time."""
    project_dir = os.path.abspath(args.project_dir)
    total, refused, synced = 0, [], 0
    with record_lock(project_dir):
        project = load_lock(project_dir)
        for _, spec, item_id in merged_specs(project_dir):
            if not os.path.exists(lock_path(spec)):
                continue
            added, problems = merge_item(project, item_id, load_lock(spec))
            total, refused, synced = total + added, refused + problems, synced + bool(added)
        if total and not refused:
            save_project_lock(project_dir, project)
    if refused:
        print(f"project tests locked: REFUSED ({len(refused)} file(s) cannot be added)")
        for line in refused:
            print(f"- {line}")
        return 1
    if total:
        print(f"project tests locked: synced {synced} item(s), {total} entr{'y' if total == 1 else 'ies'} added")
    else:
        print("project tests locked: nothing to add")
    return 0


def folder_setup(args):
    """Folder mode: point the run at the plain folder chosen with 'loop_paths.py set --folder'; CannotCheck if not."""
    folder, args.state = loop_paths.folder_state(args.folder)
    args.repo = args.folder = folder
    return folder


def folder_no_project(args):
    """Refuse a spec folder that is an item of a project: folder mode carries single runs only."""
    if item_of(args.spec_dir) is not None:
        raise loop_paths.CannotCheck(f"{args.spec_dir} is an item of a project, and folder mode has no project mode")


def folder_lock_path(args):
    """Return the lock's path inside the folder; CannotCheck when outside, as no snapshot would hold its history."""
    path = os.path.realpath(lock_path(args.spec_dir))
    if not loop_paths.inside(path, args.folder) or path == args.folder:
        raise loop_paths.CannotCheck(f"the tests lock {path} is not inside the folder {args.folder}, so no snapshot "
                                     "would hold its history: put the spec folder inside the folder")
    return os.path.relpath(path, args.folder).replace(os.sep, "/")


class FolderHistory:
    """The lock as every snapshot of the chained log held it, newest first (what History is for a git specs repo)."""

    def __init__(self, state, rel):
        """Read the lock at `rel` from every snapshot; a version that cannot be read or was unreadable is noted.

        first_label is the label of the oldest snapshot that holds a readable version of the lock.
        """
        import folder_backend

        self.locks, self.unreadable, self.first_label = [], False, None
        try:
            for _, entry in reversed(folder_backend.chain(state)):
                if rel in folder_backend.unreadable_of(entry):
                    self.unreadable = True
                    continue
                info = folder_backend.manifest_of(state, entry).get(rel)
                if info is None:
                    continue
                try:
                    content = folder_backend.blob_bytes(state, rel, info, entry["n"])
                    self.locks.append({"tasks": parse_lock(content)["tasks"]})
                    self.first_label = entry.get("label")
                except InvalidLock:
                    self.unreadable = True
        except folder_backend.Stop as error:
            raise loop_paths.CannotCheck(str(error)) from error

    def locks_of(self, folder):
        """Return every snapshot's version of the lock (the folder is the one the history was read for)."""
        return self.locks

    def unreadable_in(self, folder):
        """Say whether any snapshot's version of the lock could not be read."""
        return self.unreadable


def locks_gone(args, skip=None):
    """Return the tests locks the newest snapshot holds that are no longer at their path in the folder, bar `skip`.

    A lock that moved with its spec folder, or was deleted, is a lock whose history cannot be followed: refused.
    """
    import folder_backend

    if not os.path.exists(os.path.join(args.state, "log.jsonl")):
        return []
    try:
        entries = folder_backend.chain(args.state)
        newest = folder_backend.manifest_of(args.state, entries[-1][1]) if entries else {}
    except folder_backend.Stop as error:
        raise loop_paths.CannotCheck(str(error)) from error
    return sorted(name for name in newest if name.rsplit("/", 1)[-1] == LOCK and name != skip
                  and not os.path.lexists(os.path.join(args.folder, *name.split("/"))))


def refuse_gone(args, skip=None):
    """Refuse (CannotCheck) when a lock the newest snapshot holds is gone from its path."""
    gone = locks_gone(args, skip)
    if gone:
        raise loop_paths.CannotCheck(f"{gone[0]} held a tests lock in the newest snapshot and is gone from there"
                                     + (f" (and {len(gone) - 1} more)" if len(gone) > 1 else "")
                                     + ": a moved or deleted lock has no history to compare; put it back")


def folder_history(args):
    """Verify the snapshot store against the anchor the person kept, then return the lock's FolderHistory.

    Refused (CannotCheck) with no history for the lock at its current path, with a lock that began anywhere but at a
    snapshot 'lock' took, and with a lock the newest snapshot holds that is gone from its path.
    """
    rel = folder_lock_path(args)
    if not args.anchor:
        raise loop_paths.CannotCheck("no anchor given: pass --anchor <hash> from `folder_backend.py head`; without "
                                     "it a rewritten snapshot log cannot be told from the real one")
    loop_paths.check_folder(argparse.Namespace(folder=args.folder, anchor=args.anchor))
    refuse_gone(args, skip=rel)
    history = FolderHistory(args.state, rel)
    if not history.locks and not history.unreadable:
        raise loop_paths.CannotCheck(f"no history for this lock: no snapshot holds {rel}; run lock again (it takes "
                                     "one), then check")
    if history.locks and history.first_label != LOCK_LABEL:
        raise loop_paths.CannotCheck(f"no history for this lock: the first snapshot to hold {rel} was not taken by "
                                     "lock, so it may already hold an edited lock")
    return history


def lock_snapshot(args):
    """Take the snapshot that starts, or extends, the lock's history; its head is the anchor to keep."""
    import folder_backend

    options = argparse.Namespace(root=args.folder, state=args.state, label=LOCK_LABEL,
                                 max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)
    try:
        folder_backend.do_snapshot(options)
    except folder_backend.Stop as error:
        raise loop_paths.CannotCheck(str(error)) from error
    print("tests locked: keep the head above as your anchor (best-effort: it proves nothing if the folder's writer "
          "can also change where you keep it)")


def main(argv=None):
    """Run one of the commands; exit 0 when unchanged, 1 when changed, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="full path: record the handed-over test files before the code is written")
    rec.add_argument("--manifest", required=True, help="where to write the manifest, under .run/handoff/T[nn]/")
    rec.add_argument("files", nargs="*", help="the test files (default: everything changed since HEAD)")
    rec.set_defaults(run=record)
    lck = commands.add_parser("lock", help="add a task's tests to the lock kept in the spec folder until the merge")
    lck.add_argument("spec_dir", help="the spec folder in the specs repo")
    lck.add_argument("--task", required=True, help="task ID, for example T01")
    lck.add_argument("--commit", help="small path: the tests commit whose files are locked")
    lck.add_argument("--manifest", help="full path: the hand-over manifest 'record' wrote")
    lck.add_argument("--also", nargs="+", default=[], metavar="PATH",
                     help="more files to lock: fixtures the tests read, the test runner's configuration")
    lck.add_argument("--drop", nargs="+", default=[], metavar="PATH",
                     help="remove a wrong build-output entry of --task; a wrongly locked real file needs a person")
    lck.add_argument("--reason", help="why an already locked file has new content, or why an entry is dropped")
    lck.add_argument("--approved-by", help=("reviewer-agent, security-reviewer-agent, verifier-agent or person:<name>; "
                                           "never a code writer"))
    lck.set_defaults(run=lock)
    ver = commands.add_parser("verify-lock", help="compare every locked file with the working tree or a commit")
    ver.add_argument("spec_dir", help="the spec folder in the specs repo")
    ver.add_argument("--head", help="compare this commit instead of the working tree")
    ver.set_defaults(run=verify_lock)
    add = commands.add_parser("project-add", help="project mode: copy a merged item's lock into the project lock")
    add.add_argument("spec_dir", help="the item's spec folder in the specs repo")
    add.set_defaults(run=project_add)
    syn = commands.add_parser("project-sync", help="project mode: add every merged item the project lock is missing")
    syn.add_argument("project_dir", help="the 'project' folder in the project's folder of the specs repo")
    syn.set_defaults(run=project_sync)
    for sub in (rec, lck, ver):
        sub.add_argument("--repo", default=".", help="the repository (default: current directory)")
        sub.add_argument("--folder", help="folder mode, no git: the plain folder chosen with loop_paths.py set "
                                          "--folder; best-effort, hashes of the bytes on disk (replaces --repo)")
    ver.add_argument("--anchor", help="with --folder: the head hash you kept (folder_backend.py head); required")
    args = parser.parse_args(argv)
    if getattr(args, "folder", None):
        return loop_paths.run_folder(args.run, args)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
