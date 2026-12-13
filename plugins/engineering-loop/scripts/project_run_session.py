"""Small helpers for starting and watching one item session."""
import contextlib
import os
import signal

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
