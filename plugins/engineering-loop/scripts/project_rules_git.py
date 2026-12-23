"""Read a repository's rule files and path names from a commit, running no program the repository names."""
import os
import subprocess

import interpreter
from loop_md_base import GIT_SECONDS, GitMissing
from loop_md_gitenv import READ, read_env

MAX_FILE_BYTES = 256 * 1024
MAX_TREE_BYTES = 4 * 1024 * 1024
ORIGIN_HEAD = "refs/remotes/origin/HEAD"
NAMES = ("main", "master")


class Unreadable(Exception):
    """The folder is no repository git can read, so no rule is known."""


class Commit:
    """The commit the rules are read at, and the default branch's name when it is known."""

    def __init__(self, repo):
        self.repo = os.path.abspath(repo)
        self.env = {**read_env(self.repo), "GIT_NO_REPLACE_OBJECTS": "1"}
        self.ref, self.branch = self.pick()

    def git(self, *args, send=None):
        """Return the output bytes of one git read, or raise Unreadable."""
        argv = [*READ, "-C", self.repo, *args]
        try:
            done = subprocess.run(argv, executable=interpreter.started(argv), env=self.env, input=send,
                                  capture_output=True, check=False, timeout=GIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired, GitMissing) as error:
            raise Unreadable(str(error)) from None
        if done.returncode != 0:
            raise Unreadable(done.stderr.decode("utf-8", "replace")[:200])
        return done.stdout

    def pick(self):
        """Return (ref to read, default branch name or None): origin's default, else main or master, else HEAD."""
        wanted = [ORIGIN_HEAD] + [f"refs/{kind}/{name}" for kind in ("remotes/origin", "heads") for name in NAMES]
        listed = self.git("for-each-ref", "--format=%(refname)%00%(symref)", *wanted).decode("utf-8", "replace")
        refs = dict(line.split("\0", 1) for line in listed.split("\n") if "\0" in line)
        named = refs.get(ORIGIN_HEAD, "")
        if named.startswith("refs/remotes/origin/"):
            return named, named[len("refs/remotes/origin/"):]
        for prefix in ("refs/remotes/origin/", "refs/heads/"):
            held = [name for name in NAMES if prefix + name in refs]
            if len(held) == 1:
                return prefix + held[0], held[0]
        return "HEAD", None

    def listing(self, folder=""):
        """Return (mode, object id, size, name) of each entry of one folder of the commit."""
        spec = ["--", folder] if folder else []
        out = self.git("ls-tree", "-l", "-z", "--full-tree", self.ref, *spec)
        if len(out) > MAX_TREE_BYTES:
            raise Unreadable("the tree listing is too large")
        rows = []
        for entry in out.split(b"\0"):
            head, _, name = entry.partition(b"\t")
            fields = head.split()
            if len(fields) == 4 and fields[1] == b"blob" and fields[3].isdigit():
                rows.append((fields[0], fields[2].decode("ascii"), int(fields[3]), name.decode("utf-8", "replace")))
        return rows

    def texts(self, oids):
        """Return the bytes of each blob, in order."""
        out = self.git("cat-file", "--batch", send="".join(f"{oid}\n" for oid in oids).encode("ascii"))
        found, at = [], 0
        for _ in oids:
            end = out.index(b"\n", at)
            size = int(out[at:end].split()[2])
            found.append(out[end + 1:end + 1 + size])
            at = end + size + 2
        return found

    def existing(self, paths):
        """Return the paths, of those given, that the commit holds."""
        asked = sorted(paths)
        if not asked:
            return set()
        send = "".join(f"{self.ref}:{path}\n" for path in asked).encode("utf-8", "replace")
        lines = self.git("cat-file", "--batch-check", send=send).split(b"\n")
        return {path for path, line in zip(asked, lines) if not line.endswith((b" missing", b" ambiguous"))}


def rule_files(commit, wanted):
    """Return ([(name, text)], root names, [skipped names]) for the wanted rule files; symlinks are not read."""
    root = commit.listing()
    rows = [row for row in root if row[3].lower() in wanted["root"]]
    below = {f".github/{name}" for name in wanted["github"]}
    rows += [row for row in commit.listing(".github/") if row[3].lower() in below]
    chosen, skipped = [], []
    for mode, oid, size, name in sorted(rows, key=lambda row: row[3].lower()):
        if mode == b"120000" or size > MAX_FILE_BYTES or len(chosen) >= wanted["most"]:
            skipped.append(name)
        else:
            chosen.append((name, oid))
    texts = commit.texts([oid for _, oid in chosen]) if chosen else []
    files = [(name, data.decode("utf-8", "replace")) for (name, _), data in zip(chosen, texts)]
    return files, {row[3] for row in root}, skipped
