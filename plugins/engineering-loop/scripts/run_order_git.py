"""Read four steps of a run that its log does not hold from where they already are: git and the spec folder's files.

Used by run_order.py when it is given the production repo. The tests commit is the '[nnn] T[nn] tests:' commit in the
repo's history; the tests lock is the first commit of the specs repo that holds the task in tests-lock.json; the
commit verify ran on is the 'Commit verified:' line of verify.md; the pull request is the number in the Result line of
run-summary.md. The log's own events carry a time to the minute only, so a record is ordered against an event by whole
minutes. Each git time (author and committer) is judged alone: before the minute is in order, after it is out of
order, inside it is taken as in order (the log keeps no seconds and the build skill commits the tests and starts the
next agent within one minute; best-effort: a commit made later in that same minute reads as in order). When the two
times give different orders (an amend or a rebase moved one) or a time is not a plausible date, the step is UNREADABLE,
never FOLLOWED. Nothing here runs a model, writes a file or changes the repo. Every git call is a read with a time
limit and an output cap, run through loop_md's READ and read_env (no lazy fetch, no fsmonitor), with
--no-show-signature on each log, so a repo's own gpg.program is never run, and --end-of-options before a revision. A
history longer than MAX_COMMITS, a blob over MAX_BLOB, blobs over MAX_TOTAL in all, or a listing over MAX_LOG are
UNREADABLE, never cut short. A commit that a rebase or an amend left out of the history is UNREADABLE (history
rewritten), never BROKEN.
"""
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import threading

import loop_paths
import verify_record
from loop_md import READ, no_programs, read_env, read_text

RECORDS = ("tests-commit", "tests-lock", "verify-stamp", "pull-request")
MAX_COMMITS = 2000  # commits of one subject or one file read; a longer history is UNREADABLE, never cut short
MAX_TASK_COMMITS = 500
MAX_BLOB = 1024 * 1024  # bytes of one version of a spec folder file; a larger one is UNREADABLE
MAX_TOTAL = 64 * 1024 * 1024  # bytes of all the versions of one file read together
MAX_OUT = MAX_TOTAL + MAX_BLOB  # bytes any one git command may print to this process
MAX_LOG = 4 * 1024 * 1024  # bytes of the subject listing of the tests commits
SUBJECT_CHARS = 200  # characters of a commit subject read: '[nnn] Tnn tests:' is at the start
LATEST = 4102444800  # a git time after the year 2100 (or before 1970) is not a time to order by
GIT_SECONDS = 30
FULL_HASH = re.compile(r"[0-9a-f]{40}")
PULL_REQUEST = re.compile(r"^- Result:(.*?)(?: · Started|$)", re.MULTILINE)
PR_NUMBER = re.compile(r"#(\d+)\b")


def ask_bytes(repo, *args, data=None, limit=MAX_OUT):
    """Return (exit code, stdout bytes) of one read-only git command, or (None, why) when it cannot run, takes over
    GIT_SECONDS or prints over limit bytes (it is stopped there: no more than limit + 1 bytes are ever held)."""
    args = no_programs(args)
    made = set(loop_paths.SNAPSHOTS)
    said = io.StringIO()  # loop_md's stop() prints its refusal and exits 2; here it is the (None, why) of the contract
    try:
        with contextlib.redirect_stderr(said):
            argv, env = loop_paths.harden([*READ, "-C", repo, *args], None, read_env(repo), snapshot=True,
                                          programs=(repo, args))
    except loop_paths.NotSet as error:
        return None, f"git cannot run: {type(error).__name__}".encode()
    except SystemExit:
        why = said.getvalue().strip().removeprefix("error: ").splitlines()[:1]
        return None, f"git cannot run: {why[0] if why else 'the read stopped'}".encode()
    end = loop_paths.ender(made)
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError) as error:
        end(False)
        return None, f"git cannot run: {type(error).__name__}".encode()
    late = threading.Event()

    def expire():
        """Stop git when it has taken too long."""
        late.set()
        process.kill()

    def feed():
        """Write the input on its own thread, so a full output pipe never blocks it."""
        try:
            process.stdin.write(data)
            process.stdin.close()
        except OSError:
            pass

    timer = threading.Timer(GIT_SECONDS, expire)
    timer.start()
    if data is not None:
        threading.Thread(target=feed, daemon=True).start()
    try:
        chunks, held = [], 0
        while held <= limit:  # in chunks: a read of limit + 1 bytes would reserve them all at once
            chunk = process.stdout.read(min(65536, limit + 1 - held))
            if not chunk:
                break
            chunks.append(chunk)
            held += len(chunk)
        out = b"".join(chunks)
        if len(out) > limit:
            process.kill()
    except BaseException:
        end(False)
        raise
    finally:
        timer.cancel()
        process.stdout.close()
        process.wait()
    end(process.returncode == 0 and not late.is_set() and len(out) <= limit)
    if late.is_set():
        return None, f"git took over {GIT_SECONDS} s".encode()
    if len(out) > limit:
        return None, f"git printed more than {limit} bytes".encode()
    return process.returncode, out


def ask(repo, *args, data=None, limit=MAX_OUT):
    """Return (exit code, stdout text) of one read-only git command, as ask_bytes."""
    code, out = ask_bytes(repo, *args, data=data, limit=limit)
    return code, out.decode("utf-8", errors="replace")


def minute_of(event):
    """Return the start, in seconds, of the minute an event was recorded in, or None when it has no readable time."""
    try:
        moved = datetime.datetime.strptime(event["time"].removesuffix(" UTC") + " +0000", "%Y-%m-%d %H:%M %z")
    except (KeyError, TypeError, AttributeError, ValueError):
        return None
    return int(moved.timestamp())


def when(seconds):
    """Return a time in seconds as 'YYYY-MM-DD HH:MM UTC', or 'an unreadable time'."""
    try:
        return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, OverflowError, OSError, TypeError):
        return "an unreadable time"


def git_time(text):
    """Return a git time printed by %at or %ct as whole seconds, or None when it is not a plausible time."""
    try:
        seconds = int(text)
    except ValueError:
        return None
    return seconds if 0 <= seconds <= LATEST and text.isascii() else None


def first_implementation(events):
    """Return (line, event) of a task's first implementation start: an implementer start, or a builder start after its
    first return (the code run), whichever the log holds first; None when the task has neither."""
    returned = False
    for number, event in events:
        if event.get("stage") != "build":
            continue
        agent = event.get("agent")
        if event["kind"] == "start" and (agent == "implementer-agent" or agent == "builder-agent" and returned):
            return number, event
        if event["kind"] == "agent" and agent == "builder-agent":
            returned = True
    return None


def small_path(events):
    """Say whether a task's events hold a builder-agent start: the small path commits its tests before the code."""
    return any(event["kind"] == "start" and event.get("agent") == "builder-agent" for _, event in events)


class Records:
    """The production repo, the revision to read, and the spec folder, with what is read from them kept once."""

    def __init__(self, repo, rev, spec_dir, plain, shown):
        """Hold the places to read and run_order's two printers (a value as a token; an event as a line)."""
        self.repo, self.rev, self.spec_dir = repo, rev or "HEAD", spec_dir
        self.plain, self.shown = plain, shown
        self.cache = {}

    def grade(self, kind, events, groups):
        """Return [(task or None, outcome, proof)] for one record step; a task the step does not apply to has no row."""
        if kind in ("tests-commit", "tests-lock"):
            rows = []
            for task, group in groups.items():
                start = first_implementation(group)
                if start is None or kind == "tests-commit" and not small_path(group):
                    continue
                outcome, proof = (self.tests_commit(task, start, self.began(events)) if kind == "tests-commit"
                                  else self.tests_lock(task, start))
                rows.append((task, outcome, proof))
            return rows
        outcome, proof = (self.verify_stamp if kind == "verify-stamp" else self.pull_request)(events)
        return [(None, outcome, proof)]

    @staticmethod
    def began(events):
        """Return the start, in seconds, of the minute of the run's first event, or None when none has a time."""
        times = [minute_of(event) for _, event in events]
        return min((moment for moment in times if moment is not None), default=None)

    def order(self, moments, start, what):
        """Return (outcome, proof) for a record made at (author time, committer time) against a start (line, event).

        Each time is judged alone; when the two give different verdicts (an amend keeps the author time and moves the
        committer time, a rebase does the same) the order is UNREADABLE, never FOLLOWED.
        """
        began = minute_of(start[1])
        if began is None:
            return "UNREADABLE", f"{self.shown(*start)} has no readable time"
        if None in moments:
            return "UNREADABLE", f"{what} has a git time that is not a plausible date"
        verdicts = ["FOLLOWED" if moment < began + 60 else "BROKEN" for moment in moments]
        text = (f"{what} at {when(moments[0])}; {self.shown(*start)} recorded in the minute from {when(began)}")
        if verdicts[0] != verdicts[1]:
            return "UNREADABLE", (f"the author time ({when(moments[0])}) and the committer time ({when(moments[1])}) "
                                  f"give different orders, so an amend or a rebase may have moved it: {text}")
        if verdicts[0] == "BROKEN":
            return "BROKEN", f"out of order: {text}"
        if max(moments) < began:
            return "FOLLOWED", text
        return "FOLLOWED", f"in the start's minute, taken as before it (the log keeps no seconds): {text}"

    def tests_commit(self, task, start, began):
        """Return (outcome, proof) for a small-path task: its tests commit, made in this run, comes before the code run.

        An earlier attempt's commit with the same subject is older than the run's first event (began) and is not this
        run's, so it neither satisfies the step nor hides a later commit.
        """
        number = re.match(r"(\d+)-", os.path.basename(os.path.abspath(self.spec_dir))) if self.spec_dir else None
        shown = f"%<({SUBJECT_CHARS},trunc)%s"
        code, out = ask(self.repo, "log", "--no-show-signature", "-z", f"--format=%H%x1f%at%x1f%ct%x1f{shown}",
                        "--fixed-strings", "--grep= tests:", f"-n{MAX_COMMITS + 1}", "--end-of-options", self.rev,
                        "--", limit=MAX_LOG)
        if code != 0:
            return "UNREADABLE", f"git cannot read the history of {self.plain(self.rev)}: {self.plain(out[:60])}"
        found, lines = [], [line for line in out.split("\0") if line]
        for line in lines[:MAX_COMMITS]:
            parts = line.split("\x1f", 3)
            match = re.match(r"\[(\d+)\] " + re.escape(task) + r" tests:", parts[3]) if len(parts) == 4 else None
            if match and (number is None or match.group(1) == number.group(1)):
                found.append((git_time(parts[1]), git_time(parts[2]), parts[0], match.group(1)))
        if len(lines) > MAX_COMMITS:
            return "UNREADABLE", f"more than {MAX_COMMITS} commits mention 'tests:'; the history is too long to read"
        if any(None in item[:2] for item in found):
            return "UNREADABLE", "a commit of this task's tests has a git time that is not a plausible date"
        earlier = [item for item in found if began is not None and item[0] < began]
        found = [item for item in found if item not in earlier]
        if not found and earlier:
            return "BROKEN", (f"missing: the only '[nnn] {self.plain(task)} tests:' commit(s) in the history of "
                              f"{self.plain(self.rev)} are from before this run began ({when(began)})")
        if not found:
            shallow = ask(self.repo, "rev-parse", "--is-shallow-repository")[1].strip() == "true"
            if shallow:
                return "UNREADABLE", "the repo is a shallow clone; the tests commit may be in the part not here"
            return "BROKEN", (f"missing: no commit '[nnn] {self.plain(task)} tests:' in the history of "
                              f"{self.plain(self.rev)}")
        if number is None and len({item[3] for item in found}) > 1:
            return "UNREADABLE", "commits of several specs name this task and the spec folder has no number"
        first, committed, sha, _ = min(found)
        return self.order((first, committed), start, f"tests commit {sha[:12]}")

    def spec_repo(self):
        """Return (root of the repo holding the spec folder, the folder's path in it), or (None, why)."""
        if not self.spec_dir or not os.path.isdir(self.spec_dir):
            return None, "no spec folder is known (give --spec-folder)"
        code, out = ask(self.spec_dir, "rev-parse", "--show-toplevel")
        if code != 0 or not out.strip():
            return None, "the spec folder is not in a git repository"
        root = os.path.realpath(out.strip())
        return root, os.path.relpath(os.path.realpath(self.spec_dir), root).replace(os.sep, "/")

    def history(self, name):
        """Return ([(commit, seconds, text)], '') for the commits that changed a spec folder file, oldest first."""
        key = ("history", name)
        if key in self.cache:
            return self.cache[key]
        root, rel = self.spec_repo()
        if root is None:
            self.cache[key] = (None, rel)
            return self.cache[key]
        path = name if rel == "." else f"{rel}/{name}"
        code, out = ask(root, "log", "--no-show-signature", "--reverse", "--format=%H%x1f%at%x1f%ct",
                        f"-n{MAX_COMMITS + 1}",
                        "--end-of-options", "HEAD", "--", path)
        lines = [line for line in out.splitlines() if line] if code == 0 else []
        if code != 0 or len(lines) > MAX_COMMITS:
            self.cache[key] = (None, f"git cannot read the history of {name}" if code != 0
                               else f"more than {MAX_COMMITS} commits changed {name}")
            return self.cache[key]
        names = [f"{line.split(chr(31))[0]}:{path}" for line in lines]
        texts = self.blob_texts(root, names)
        rows = [line.split("\x1f") for line in lines]
        self.cache[key] = ([(row[0], (git_time(row[1]), git_time(row[2])), text) for row, text in zip(rows, texts)], "")
        return self.cache[key]

    @staticmethod
    def blob_texts(root, names):
        """Return the text of each 'commit:path': '' when the path is not in the commit, None when its blob is over
        MAX_BLOB (or the blobs so far are over MAX_TOTAL), which is never read."""
        if not names:
            return []
        code, sizes = ask(root, "cat-file", "--batch-check", data=("\n".join(names) + "\n").encode())
        heads = sizes.splitlines()
        if code != 0 or len(heads) != len(names):
            return [None] * len(names)
        texts, wanted, total = [""] * len(names), [], 0
        for index, head in enumerate(heads):
            parts = head.split()
            if len(parts) == 3 and parts[1] == "blob" and parts[2].isdigit():
                total += int(parts[2])
                if int(parts[2]) > MAX_BLOB or total > MAX_TOTAL:
                    texts[index] = None
                else:
                    wanted.append(index)
        if not wanted:
            return texts
        code, data = ask_bytes(root, "cat-file", "--batch", data=("\n".join(names[i] for i in wanted) + "\n").encode())
        at = 0
        for index in wanted:
            end = data.find(b"\n", at) if code == 0 else -1
            head = data[at:end].split() if end >= 0 else []
            if len(head) == 3 and head[1] == b"blob" and head[2].isdigit():
                size = int(head[2])
                texts[index] = data[end + 1:end + 1 + size].decode("utf-8", errors="replace")
                at = end + 1 + size + 1
            else:
                texts[index] = None
        return texts

    def first_holding(self, name, holds):
        """Return ((commit, (author, committer time)), '') of the first commit whose file holds(text), or why not."""
        commits, why = self.history(name)
        if commits is None:
            return None, why
        for commit, moments, text in commits:
            if text is None:
                return None, f"a version of {name} is over {MAX_BLOB // 1024} KiB, or the versions are too many bytes"
            if text and holds(text):
                return (commit, moments), ""
        return None, ""

    def working(self, name):
        """Return the text of a spec folder file in the working tree, or None."""
        path = os.path.join(self.spec_dir or "", name)
        try:
            return read_text(path) if self.spec_dir and os.path.isfile(path) else None
        except (OSError, UnicodeDecodeError):
            return None

    def tests_lock(self, task, start):
        """Return (outcome, proof) for a task: the tests lock holds it in a commit made before the code run."""
        def holds(text):
            """Say whether a lock file's text holds the task."""
            try:
                tasks = json.loads(text).get("tasks")
            except (ValueError, AttributeError, RecursionError):
                return False
            return isinstance(tasks, dict) and task in tasks
        found, why = self.first_holding("tests-lock.json", holds)
        if why:
            return "UNREADABLE", why
        if found is None:
            now = self.working("tests-lock.json")
            if now is not None and holds(now):
                return "UNREADABLE", f"the lock holds {self.plain(task)} in the working tree only, never in a commit"
            return "BROKEN", f"missing: tests-lock.json holds no entry for {self.plain(task)}"
        return self.order(found[1], start, f"tests lock committed in {found[0][:12]}")

    def contains(self, repo, older, newer):
        """Return True, False, or None (git could not tell) for 'older is an ancestor of, or is, newer'."""
        code, _ = ask(repo, "merge-base", "--is-ancestor", "--end-of-options", older, newer)
        return True if code == 0 else False if code == 1 else None

    def verify_stamp(self, events):
        """Return (outcome, proof): the commit verify.md names holds every task commit and is in the repo's history."""
        if not any(event["kind"] == "start" and event.get("agent") == "verifier-agent" for _, event in events):
            return "UNREACHED", "no start of verifier-agent"
        text = self.working("verify.md")
        if text is None:
            return "UNREADABLE", "no verify.md in the spec folder"
        stamped = verify_record.header(text)[0]
        if stamped is None or not FULL_HASH.fullmatch(stamped):
            return "UNREADABLE", "verify.md has no 'Commit verified:' of 40 characters"
        tasks = sorted({str(item) for _, event in events if event["kind"] == "task" for item in event.get("commit", [])
                        if isinstance(event.get("commit"), list)})
        if not tasks:
            return "UNREADABLE", "no task event records a commit to compare the stamped commit with"
        if len(tasks) > MAX_TASK_COMMITS:
            return "UNREADABLE", f"more than {MAX_TASK_COMMITS} task commits"
        inside = self.contains(self.repo, stamped, self.rev)
        if inside is None:
            return "UNREADABLE", f"git cannot place the stamped commit {stamped[:12]} in this repo"
        if not inside:
            return "UNREADABLE", (f"history rewritten: the stamped commit {stamped[:12]} is not in the history of "
                                  f"{self.plain(self.rev)}")
        for item in tasks:
            code, full = ask(self.repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{item}^{{commit}}")
            held = self.contains(self.repo, full.strip(), stamped) if code == 0 and item[:1] != "-" else None
            if held is None:
                return "UNREADABLE", f"git cannot place the task commit {self.plain(item)} in this repo"
            if not held and not self.contains(self.repo, full.strip(), self.rev):
                return "UNREADABLE", (f"history rewritten: the task commit {self.plain(item)} is not in the history of "
                                      f"{self.plain(self.rev)}")
            if not held:
                return "BROKEN", f"verify ran on {stamped[:12]}, which does not hold the task commit {self.plain(item)}"
        return "FOLLOWED", (f"verify.md stamps {stamped[:12]}, in the history of {self.plain(self.rev)}, holding "
                            f"{len(tasks)} task commit(s)")

    def pull_request(self, events):
        """Return (outcome, proof): the run summary names a pull request only after verify.md was first committed."""
        def named(text):
            """Return the pull request number the Result line of a run summary names, or None."""
            line = PULL_REQUEST.search(text)
            number = PR_NUMBER.search(line.group(1)) if line else None
            return number.group(1) if number else None
        record, why = self.first_holding("verify.md", lambda text: FULL_HASH.fullmatch(
            verify_record.header(text)[0] or "") is not None)
        opened, other = self.first_holding("run-summary.md", lambda text: named(text) is not None)
        if why or other:
            return "UNREADABLE", why or other
        if opened is None:
            now = self.working("run-summary.md")
            if now is not None and named(now):
                return "UNREADABLE", "the run summary names a pull request in the working tree only, never in a commit"
            return "UNREACHED", "no run summary names a pull request"
        if record is None:
            return "BROKEN", (f"missing: a pull request is named in {opened[0][:12]}; "
                              "no commit holds a verification record")
        if record[0] == opened[0]:
            return "UNREADABLE", f"verify.md and the pull request first appear in one commit, {opened[0][:12]}"
        root, _ = self.spec_repo()
        first = self.contains(root, record[0], opened[0])
        if first is None or first and self.contains(root, opened[0], record[0]) is None:
            return "UNREADABLE", "git cannot order the two commits"
        if first:
            return "FOLLOWED", (f"verify.md first committed in {record[0][:12]}, "
                                f"before the pull request in {opened[0][:12]}")
        if self.contains(root, opened[0], record[0]):
            return "BROKEN", (f"out of order: the pull request is named in {opened[0][:12]}, "
                              f"verify.md first in {record[0][:12]}")
        return "UNREADABLE", "the two commits are on different lines of history"
