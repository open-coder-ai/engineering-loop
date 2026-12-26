"""The copy of one project's records in the loop's home: a bare git repository, one commit for each step that changed
something. Its folder is `witness/<the records' id>/`, its git folder `.git` in there."""
import atexit
import contextlib
import hashlib
import os
import re
import time

import interpreter
import loop_paths
from gate_confread_lock import OPEN_SAFELY, lock_taken
from loop_paths_files import NotSet
from loop_unasked import UNASKED

FOLDER = "witness"
RECORDS = "refs/heads/records"  # the files as the loop left them
PAST = "refs/past/"  # the records' own branch, as far as it was seen
HINT = "engineering-loop-seen"  # in the records' git folder: the copy's commit after the last step there
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
WAIT, PAUSE = 5, 0.02  # seconds for another step's turn, and between two tries
LIMIT = 120  # seconds one git call may take
ACCEPT = interpreter.script_command(os.path.join(os.path.dirname(os.path.abspath(__file__)), "records_accept.py"),
                                   "accept-notes").replace("{", "{{").replace("}", "}}")  # it is put in a template
LOST = ("the loop's home keeps a copy of this project's notes in {path}, and {what}. Nothing was changed. Run the step "
        "again; if this comes back, a person runs this in the project's folder: " + ACCEPT + "{said}")
BUSY = "another step of the loop is using the notes' copy in {path}, so nothing was changed; run the step again"
HOME = ("the loop's home at {path} can't be written ({why}), so nothing was changed. Make that folder writable, then "
        "run the step again")


GIVEN = {}  # {the file of waiting words: those this process was given to say}, taken out of it when it ends


class Unvouched(NotSet):
    """The loop's home cannot say that these records are the ones the loop left."""


class NotNow(Unvouched):
    """The copy is in use or the home can't be written: it says nothing about the records."""


def blob_id(data):
    """Return the name git gives a file's contents."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def quoted(name):
    """Return a path as fast-import reads it."""
    raw = os.fsencode(name).replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n")
    return b'"' + raw + b'"'


class Store:
    """One project's copy. Everything but the two paths is asked of git anew."""

    def __init__(self, home, ident):
        self.folder = os.path.join(home, FOLDER, ident)
        self.path = os.path.join(self.folder, ".git")

    def run(self, *args, data=None):
        """Run git in the copy with no hook, no program and none of the person's settings; return the process."""
        flags = [f"--git-dir={self.path}", *UNASKED, "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                 *loop_paths.UNSIGNED]
        return loop_paths.run_git_in(self.folder, args, flags=flags, env=loop_paths.specs_env(), input=data,
                                     capture_output=True, check=False, timeout=LIMIT)

    def git(self, *args, data=None):
        """Run git and return its output, bytes; Unvouched when it fails."""
        done = self.run(*args, data=data)
        if done.returncode != 0:
            raise self.lost("git cannot read or write it", done.stderr)
        return done.stdout

    def lost(self, what, said=b""):
        """Return the refusal that says what is wrong with the copy."""
        lines = said.decode("utf-8", "replace").strip().splitlines()
        return Unvouched(LOST.format(what=what, path=self.folder, said=f" (git: {lines[0]})" if lines else ""))

    @contextlib.contextmanager
    def turn(self):
        """Hold the copy for one look or one write. The lock is the system's own: it ends with its holder."""
        path, until = os.path.join(self.folder, "lock"), time.monotonic() + WAIT
        try:
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | OPEN_SAFELY, 0o600)
        except OSError as error:
            raise NotNow(HOME.format(path=os.path.dirname(os.path.dirname(self.folder)),
                                     why=error.strerror)) from error
        try:
            while not lock_taken(descriptor):
                if time.monotonic() > until:
                    raise NotNow(BUSY.format(path=self.folder))
                time.sleep(PAUSE)
            yield self
        finally:
            os.close(descriptor)

    def told(self, words, later):
        """Return the words to say now, with those that waited; with `later` they are left for the next look. Those that
        waited are taken out when this process ends: one that is cut off has not said them."""
        path = os.path.join(self.folder, "unsaid")
        if later:
            if words:
                with open(path, "a", encoding="utf-8", newline="\n") as handle:
                    handle.write(words + "\n")
            return words
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except FileNotFoundError:
            return words
        waited = text.removeprefix(GIVEN.get(path, "")).splitlines()
        if path not in GIVEN:
            atexit.register(self.heard, path)
        GIVEN[path] = text
        return "\n".join([*waited, *([words] if words else [])])

    def heard(self, path):
        """Take the words this process has said out of those that wait; others that came meanwhile stay."""
        if not os.path.exists(path):
            return
        with contextlib.suppress(OSError, NotSet), self.turn():
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            if text.startswith(GIVEN[path]):
                rest = text[len(GIVEN[path]):]
                loop_paths.write_atomic(path, rest) if rest else os.remove(path)

    def there(self):
        """Say whether a copy was made."""
        return os.path.lexists(self.path)

    def make(self):
        """Make an empty copy."""
        self.git("init", "-q", "--bare", "--template=")

    def refs(self):
        """Return {ref: commit} of the copy."""
        rows = self.git("for-each-ref", "--format=%(objectname) %(refname)").decode("utf-8", "surrogateescape")
        return {name: ident for ident, _, name in (row.partition(" ") for row in rows.splitlines())}

    def listed(self):
        """Return {path in the records: blob} of the last commit."""
        found = {}
        for row in self.git("ls-tree", "-r", "-z", "--full-tree", RECORDS).split(b"\0"):
            about, _, name = row.partition(b"\t")
            if name:
                found[os.fsdecode(name)] = about.split()[2].decode("ascii")
        return found

    def contents(self, ids):
        """Return {blob: bytes}; a blob whose bytes are not the ones it is named for is refused."""
        ids = sorted(set(ids))
        out, at, found = self.git("cat-file", "--batch", data="".join(f"{one}\n" for one in ids).encode()), 0, {}
        for ident in ids:
            end = out.find(b"\n", at)
            words = out[at:end].split()
            size = int(words[2]) if len(words) == 3 and words[1] == b"blob" else -1
            data = out[end + 1:end + 1 + size]
            if size < 0 or blob_id(data) != ident:
                raise self.lost("a part of it is missing or damaged")
            found[ident], at = data, end + size + 2
        return found

    def save(self, step, changes, after=None):
        """Commit {path: bytes, or None for a file that goes}, whole or not at all."""
        words = step.encode("utf-8", "replace")
        stream = [b"commit " + RECORDS.encode() + b"\ncommitter engineering-loop <> now\ndata %d\n" % len(words), words,
                  b"\n"]
        stream += [b"from " + after.encode() + b"\n"] if after else []
        for name, data in sorted(changes.items()):
            if data is None:
                stream.append(b"D " + quoted(name) + b"\n")
            else:
                stream += [b"M 100644 inline " + quoted(name) + b"\ndata %d\n" % len(data), data, b"\n"]
        self.git("fast-import", "--quiet", "--date-format=now", "--done", data=b"".join([*stream, b"\ndone\n"]))

    def new_found(self):
        """Make a folder, named for the time, that takes what lay there when it was put back; return it."""
        place = os.path.join(self.folder, "found", time.strftime("%Y-%m-%d-%H%M%S"))
        for number in range(1, 10_000):
            path = place if number == 1 else f"{place}-{number}"
            with contextlib.suppress(FileExistsError):
                os.makedirs(path)
                return path
        raise self.lost(f"no folder could be made beside {place}")

    def newer(self, hint, tip):
        """Say whether the records name a state of the copy that this one does not lead back to."""
        return bool(COMMIT.match(hint)) and hint != tip \
            and self.run("merge-base", "--is-ancestor", hint, tip).returncode != 0
