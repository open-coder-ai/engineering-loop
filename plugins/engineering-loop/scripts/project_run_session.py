"""Small helpers for starting and watching one item session."""
import contextlib
import json
import os
import re
import signal
import time

from project_run_base import layout2


FEATURE_ENV = "ENGINEERING_LOOP_FEATURE"  # layout 2: the feature a session is run for (best-effort for the gate)


def settings_path(stem):
    """Return a session's settings file path with forward slashes only: the agent reads one, and Windows takes it."""
    return (stem + ".settings.json").replace(os.sep, "/")


def growth_mark(paths):
    """Return a value that changes whenever one of the files appears, grows or is written."""
    mark = []
    for path in sorted(paths):
        with contextlib.suppress(OSError):
            info = os.stat(path)
            mark.append((path, info.st_size, info.st_mtime_ns))
    return tuple(mark)


def texts_of(process, chunks):
    """Return (stdout, stderr) from the bytes read from each pipe, decoded as the pipe would; None for no pipe."""
    texts = []
    for pipe in (process.stdout, process.stderr):
        raw = b"".join(list(chunks.get(pipe, [])))
        texts.append(None if pipe is None else raw.decode(pipe.encoding, pipe.errors or "strict")
                     if hasattr(pipe, "encoding") else raw)
    return tuple(texts)


JOB_KILL_ON_CLOSE = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
JOB_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation


def job_limits(ctypes):
    """Return a JOBOBJECT_EXTENDED_LIMIT_INFORMATION whose limit is: kill every process of the job when it closes."""
    big, word, size = ctypes.c_int64, ctypes.c_uint32, ctypes.c_size_t

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", big), ("PerJobUserTimeLimit", big), ("LimitFlags", word),
                    ("MinimumWorkingSetSize", size), ("MaximumWorkingSetSize", size), ("ActiveProcessLimit", word),
                    ("Affinity", size), ("PriorityClass", word), ("SchedulingClass", word)]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("Reads", "Writes", "Others", "ReadBytes", "WriteBytes",
                                                         "OtherBytes")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters), ("ProcessMemoryLimit", size),
                    ("JobMemoryLimit", size), ("PeakProcessMemoryUsed", size), ("PeakJobMemoryUsed", size)]

    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = JOB_KILL_ON_CLOSE
    return limits


def finding_lines(said, limit=400):
    """Return ': <the check's lines on one line>' cut at limit characters, or '' when it printed nothing."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    lines = [line[1:].strip() if line.startswith("- ") else line for line in lines]
    text = " ".join(lines)
    return f": {text if len(text) <= limit else text[:limit - 3] + '...'}" if text else ""


def new_item():
    """Return the status entry of an item that has not run."""
    return {"state": "waiting", "spec": None, "commit": None, "agent_runs": 0, "reason": None,
            "attempts": 0, "elapsed": 0.0, "floor": None, "base": None}


def session_folder(ctx):
    """Return the folder an item session starts in: its own work checkout (layout 2), else the production clone."""
    return ctx.get("work") or ctx["production"]


def session_names(ctx, feature):
    """Return the variables that name a feature's session: its feature, and the app's project folder, which is its
    work checkout (the gate judges every call by it). Nothing in layout 1, or with no work checkout."""
    if not (layout2(ctx) and ctx.get("work")):
        return {}
    return {FEATURE_ENV: feature or "", "CLAUDE_PROJECT_DIR": os.path.realpath(ctx["work"])}


def reserve(status, item, usd, session=None):
    """Record on the item's run (project_step's claim) its live session and the dollars it may spend; None clears."""
    claim = (status.get("runs") or {}).get(item)
    if isinstance(claim, dict):
        claim.pop("flying", None)
        claim["session"] = session
        if usd is not None:
            claim["flying"] = usd


def hold_signals():
    """Note a termination signal instead of acting on it, while a session is launched and recorded and the project
    lock is let go; return what was noted."""
    noted = {"came": [], "handlers": {}}
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        with contextlib.suppress(ValueError):  # not the main thread: no signal is delivered here, none is held
            if number is not None:
                noted["handlers"][number] = signal.signal(number, lambda number, frame: noted["came"].append(number))
    return noted


def release_signals(noted, act=True):
    """Put the handlers back; act now on the first signal that came meanwhile, as if it had just arrived.

    The signals are blocked while the handlers go back (where the platform can block them), so one that comes then
    reaches a handler only once all of them are back: never one put back while the others still only note.
    """
    numbers = set(noted["handlers"])
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, numbers) if numbers and hasattr(signal, "pthread_sigmask") \
        else None
    try:
        for number, handler in noted["handlers"].items():
            signal.signal(number, signal.SIG_DFL if handler is None else handler)
    finally:
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
    if act and noted["came"]:
        signal.raise_signal(noted["came"][0])


def add_elapsed(entry, before, begun):
    """Set an item's elapsed seconds to what its earlier sessions took plus this one's so far (no item: no entry)."""
    if entry is not None:
        entry["elapsed"] = before + time.monotonic() - begun


def span(seconds):
    """Return a length of time as 45s, 4m30s or 1h02m03s."""
    hours, rest = divmod(max(0, int(seconds + 0.5)), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h{minutes:02d}m{secs:02d}s" if hours else f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"


AGENT_TOOLS = ("Agent", "Task")  # the tool calls that start a subagent


def subagent_left(text):
    """Return whether a session's stream output ends with a subagent that had not reported back (best-effort).

    Print mode stops background work after its idle ceiling and drops the partial result, so a session whose
    orchestrator ended its turn while the verifier ran leaves no result. The rows read: a `task_started` system row
    opens a task, a `task_notification` row closes it; when a stream carries no task rows, a subagent call made with
    `run_in_background` that no notification answers counts. Anything unreadable counts as none.
    """
    started, finished, launched = set(), set(), 0
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get("type") == "system" and row.get("subtype") in ("task_started", "task_notification"):
            kind, task = str(row.get("task_type") or "agent"), row.get("task_id")
            if "agent" in kind and isinstance(task, str):
                (started if row["subtype"] == "task_started" else finished).add(task)
            continue
        message = row.get("message")
        for part in message.get("content") if isinstance(message, dict) and isinstance(message.get("content"), list) \
                else []:
            if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") in AGENT_TOOLS \
                    and isinstance(part.get("input"), dict) and part["input"].get("run_in_background") is True:
                launched += 1
    return bool(started - finished) if started else launched > len(finished)


NAME = re.compile(r"[A-Za-z0-9_.:-]{1,40}")  # a tool's or an item's name
PATH = re.compile(r"[\w./\\:@+~ -]{1,200}")  # no "=", quote, comma or bracket: `password=abc` is never a path


class Progress:
    """Print one line when a session starts, one a minute while it runs and one when it ends.

    A line holds names, sizes and times only: never what a command printed, a file held or a tool was given beyond
    the tool's name and one path, and a path with anything but plain name characters in it is left out.
    """

    EVERY = 2  # heartbeats between lines: the driver wakes every 30 s, so a line a minute
    TAIL = 65536  # bytes read from the end of the session's output to find its last tool call
    CUT = 80

    def __init__(self, stem, item, mode, begun, deadline):
        self.output, self.begun, self.beats = stem + ".out", begun, 0
        self.label = f"[{item if isinstance(item, str) and NAME.fullmatch(item) else 'session'}]"
        self.mode, self.limit = mode, deadline - begun

    def say(self, text):
        """Print a line now, flushed: a person watching a long run sees it as it comes."""
        with contextlib.suppress(OSError, ValueError):  # a closed or broken stdout never ends a session
            print(f"{self.label} {text}", flush=True)

    def start(self):
        """Say that the session started, with its mode and time limit."""
        self.say(f"session started, mode {self.mode}, time limit {span(self.limit)}")
        return self

    def tick(self, last_progress, mark=()):
        """Count a heartbeat; on every second one say how long the session has run and how much it has written."""
        self.beats += 1
        if self.beats % self.EVERY:
            return
        now = time.monotonic()
        size = sum(item[1] for item in mark) or self.size_of(self.output)
        step = self.last_step(mark)
        self.say(f"session running {span(now - self.begun)}, last activity {span(now - last_progress)} ago, "
                 f"transcript {size // 1024} KB" + (f", last step: {step}" if step else ""))

    def end(self, process, finished):
        """Say that the session ended, with its exit code, or that the driver ended it, and how long it ran."""
        code = getattr(process, "returncode", None)
        how = f"exit {code}" if finished and isinstance(code, int) else "ended by the driver" if not finished \
            else "exit unknown"
        self.say(f"session ended, {how}, elapsed {span(time.monotonic() - self.begun)}")

    @staticmethod
    def size_of(path):
        """Return a file's size in bytes, 0 when it is not there."""
        with contextlib.suppress(OSError):
            return os.path.getsize(path)
        return 0

    def last_step(self, mark=()):
        """Return 'Tool path' for the last tool call in the watched transcripts (newest first), else in the
        session's output; cut short, '' when none can be read."""
        newest = [item[0] for item in sorted(mark, key=lambda item: item[2], reverse=True)[:3]]
        for path in newest + [self.output]:
            for line in reversed(self.tail_of(path)):
                for call in reversed(self.calls(line)):
                    return call[:self.CUT]
        return ""

    def tail_of(self, path):
        """Return the lines of the last TAIL bytes of a file, without the first, which may be cut; [] if unreadable."""
        try:
            with open(path, "rb") as handle:
                size = handle.seek(0, os.SEEK_END)
                handle.seek(max(0, size - self.TAIL))
                return handle.read().decode("utf-8", "replace").splitlines()[1 if size > self.TAIL else 0:]
        except OSError:
            return []

    def calls(self, line):
        """Return the 'Tool path' texts of the tool calls in one line of stream output; none for any other line."""
        try:
            row = json.loads(line)
        except ValueError:
            return []
        message = row.get("message") if isinstance(row, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        found = []
        for part in content if isinstance(content, list) else []:
            name = part.get("name") if isinstance(part, dict) and part.get("type") == "tool_use" else None
            if not isinstance(name, str) or not NAME.fullmatch(name):
                continue
            given = part.get("input") if isinstance(part.get("input"), dict) else {}
            keys = () if name == "Bash" else ("file_path", "path", "notebook_path", "pattern")  # a command: never
            path = next((given[key] for key in keys if key in given), None)
            found.append(f"{name} {path}" if isinstance(path, str) and PATH.fullmatch(path) else name)
        return found
