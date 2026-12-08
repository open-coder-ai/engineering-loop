"""Read four steps of a run that its log does not hold from where they already are: git and the spec folder's files.

Used by run_order.py when it is given the production repo. The tests commit is the '[nnn] T[nn] tests:' commit in the
repo's history; the tests lock is the first commit of the specs repo that holds the task in tests-lock.json; the
commit verify ran on is the 'Commit verified:' line of verify.md; the pull request is the number in the Result line of
run-summary.md. The log's own events carry a time to the minute only, so a record is ordered against an event by whole
minutes: earlier minute, later minute, or the same minute (UNREADABLE, never a guess). Nothing here runs a model,
writes a file or changes the repo; every git call is a read with a time limit, and a history longer than MAX_COMMITS
is UNREADABLE.
"""
import datetime
import json
import os
import re
import subprocess

import verify_record
from loop_md import READ, read_env, read_text

RECORDS = ("tests-commit", "tests-lock", "verify-stamp", "pull-request")
MAX_COMMITS = 2000  # commits of one subject or one file read; a longer history is UNREADABLE, never cut short
MAX_TASK_COMMITS = 500
GIT_SECONDS = 30
FULL_HASH = re.compile(r"[0-9a-f]{40}")
PULL_REQUEST = re.compile(r"^- Result:(.*?)(?: · Started|$)", re.MULTILINE)
PR_NUMBER = re.compile(r"#(\d+)\b")


def ask(repo, *args, data=None):
    """Return (exit code, stdout) of one read-only git command in a folder, or (None, why) when it cannot run."""
    try:
        done = subprocess.run([*READ, "-C", repo, *args], capture_output=True, input=data, check=False,
                              timeout=GIT_SECONDS, env=read_env(repo))
    except subprocess.TimeoutExpired:
        return None, f"git took over {GIT_SECONDS} s"
    except OSError as error:
        return None, f"git cannot run: {type(error).__name__}"
    return done.returncode, done.stdout.decode("utf-8", errors="replace")


def minute_of(event):
    """Return the start, in seconds, of the minute an event was recorded in, or None when it has no readable time."""
    try:
        moved = datetime.datetime.strptime(event["time"], "%Y-%m-%d %H:%M UTC")
    except (KeyError, TypeError, ValueError):
        return None
    return int(moved.replace(tzinfo=datetime.timezone.utc).timestamp())


def when(seconds):
    """Return a time in seconds as 'YYYY-MM-DD HH:MM UTC'."""
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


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
                outcome, proof = (self.tests_commit if kind == "tests-commit" else self.tests_lock)(task, start)
                rows.append((task, outcome, proof))
            return rows
        outcome, proof = (self.verify_stamp if kind == "verify-stamp" else self.pull_request)(events)
        return [(None, outcome, proof)]

    def order(self, moment, start, what):
        """Return (outcome, proof) for a record made at a time against an implementation start (line, event)."""
        began = minute_of(start[1])
        if began is None:
            return "UNREADABLE", f"{self.shown(*start)} has no readable time"
        text = f"{what} at {when(moment)}; {self.shown(*start)} recorded in the minute from {when(began)}"
        if moment < began:
            return "FOLLOWED", text
        if moment >= began + 60:
            return "BROKEN", f"out of order: {text}"
        return "UNREADABLE", f"the same minute, so the order cannot be told: {text}"

    def tests_commit(self, task, start):
        """Return (outcome, proof) for a small-path task: its tests commit comes before the code run."""
        number = re.match(r"(\d+)-", os.path.basename(os.path.abspath(self.spec_dir))) if self.spec_dir else None
        code, out = ask(self.repo, "log", self.rev, "-z", "--format=%H%x1f%ct%x1f%s", "--fixed-strings",
                        "--grep= tests:", f"-n{MAX_COMMITS + 1}")
        if code != 0:
            return "UNREADABLE", f"git cannot read the history of {self.plain(self.rev)}: {self.plain(out[:60])}"
        found, lines = [], [line for line in out.split("\0") if line]
        for line in lines[:MAX_COMMITS]:
            parts = line.split("\x1f", 2)
            match = re.match(r"\[(\d+)\] " + re.escape(task) + r" tests:", parts[2]) if len(parts) == 3 else None
            if match and parts[1].isdigit() and (number is None or match.group(1) == number.group(1)):
                found.append((int(parts[1]), parts[0], match.group(1)))
        if len(lines) > MAX_COMMITS:
            return "UNREADABLE", f"more than {MAX_COMMITS} commits mention 'tests:'; the history is too long to read"
        if not found:
            shallow = ask(self.repo, "rev-parse", "--is-shallow-repository")[1].strip() == "true"
            if shallow:
                return "UNREADABLE", "the repo is a shallow clone; the tests commit may be in the part not here"
            return "BROKEN", (f"missing: no commit '[nnn] {self.plain(task)} tests:' in the history of "
                              f"{self.plain(self.rev)}")
        if number is None and len({item[2] for item in found}) > 1:
            return "UNREADABLE", "commits of several specs name this task and the spec folder has no number"
        moment, sha, _ = min(found)
        return self.order(moment, start, f"tests commit {sha[:12]}")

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
        code, out = ask(root, "log", "--reverse", "--format=%H%x1f%ct", f"-n{MAX_COMMITS + 1}", "--", path)
        lines = [line for line in out.splitlines() if line] if code == 0 else []
        if code != 0 or len(lines) > MAX_COMMITS:
            self.cache[key] = (None, f"git cannot read the history of {name}" if code != 0
                               else f"more than {MAX_COMMITS} commits changed {name}")
            return self.cache[key]
        names = [f"{line.split(chr(31))[0]}:{path}" for line in lines]
        texts = self.blob_texts(root, names)
        self.cache[key] = ([(line.split("\x1f")[0], int(line.split("\x1f")[1]), text)
                            for line, text in zip(lines, texts)], "")
        return self.cache[key]

    @staticmethod
    def blob_texts(root, names):
        """Return the text of each 'commit:path' (empty when the path is not in it), through one git process."""
        if not names:
            return []
        try:
            done = subprocess.run([*READ, "-C", root, "cat-file", "--batch"], capture_output=True, check=False,
                                  input=("\n".join(names) + "\n").encode(), timeout=GIT_SECONDS, env=read_env(root))
        except (subprocess.TimeoutExpired, OSError):
            return [""] * len(names)
        data, texts, at = done.stdout, [], 0
        for _ in names:
            end = data.find(b"\n", at)
            head = data[at:end].split() if end >= 0 else []
            if len(head) == 3 and head[1] == b"blob" and head[2].isdigit():
                size = int(head[2])
                texts.append(data[end + 1:end + 1 + size].decode("utf-8", errors="replace"))
                at = end + 1 + size + 1
            else:
                texts.append("")
                at = end + 1 if end >= 0 else len(data)
        return texts

    def first_holding(self, name, holds):
        """Return ((commit, seconds), '') of the first commit whose file satisfies holds(text), else (None, why)."""
        commits, why = self.history(name)
        if commits is None:
            return None, why
        for commit, seconds, text in commits:
            if text and holds(text):
                return (commit, seconds), ""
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
        code, _ = ask(repo, "merge-base", "--is-ancestor", older, newer)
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
            return "BROKEN", f"the stamped commit {stamped[:12]} is not in the history of {self.plain(self.rev)}"
        for item in tasks:
            code, full = ask(self.repo, "rev-parse", "--verify", "--quiet", f"{item}^{{commit}}")
            held = self.contains(self.repo, full.strip(), stamped) if code == 0 and item[:1] != "-" else None
            if held is None:
                return "UNREADABLE", f"git cannot place the task commit {self.plain(item)} in this repo"
            if not held:
                return "BROKEN", f"verify ran on {stamped[:12]}, which does not hold the task commit {self.plain(item)}"
        return "FOLLOWED", f"verify.md stamps {stamped[:12]}, in the history of {self.plain(self.rev)}, holding " \
                           f"{len(tasks)} task commit(s)"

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
