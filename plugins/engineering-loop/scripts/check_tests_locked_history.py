"""The committed history of the tests locks in check_tests_locked.py (H5 split, moved unchanged)."""
import os
import re
import subprocess
import time
import loop_paths
from loop_md import stop
from check_tests_locked_files import HistoryUnreadable
from check_tests_locked_git import git_run
from check_tests_locked_parse import ITEM, InvalidLock, parse_lock, spec_key, split_of


MAX_BYTES = 2 * 1024 * 1024
HISTORY_SECONDS = 120
HISTORY_BYTES = 128 * 1024 * 1024
BLOB_BATCH = 50
BLOB_MODES = ("100644", "100755", "120000")
UNREADABLE = "the specs history could not be read in full"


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
    project, layout2 = "" if project == "." else project, split_of(spec_dir) is not None
    kept = loop_paths.GIT_CACHE  # one gate hook call: the second read of a project's history is the first one's
    if kept is None:
        return History(root, project, layout2)
    key = ("history", root, project, layout2)
    if key not in kept:
        kept[key] = History(root, project, layout2)
    return kept[key]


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
