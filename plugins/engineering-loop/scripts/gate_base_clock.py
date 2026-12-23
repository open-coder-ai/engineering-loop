"""The loop gate's errors and the hook's clock."""
import contextlib
import io
import os
import re
import time


class CannotCheck(Exception):
    """The gate could not read what it needs, so it has no verdict."""


class OutOfTime(Exception):
    """The hook used the time it was given; it refuses what it could not finish checking."""


class DryRun(str):
    """A refusal that comes from a dry run's containment, so the hook can say the dry run refused it."""


CLOCK = {"deadline": None, "expired": False, "late": None}  # late: the question that ran into its own limit


def asked(command):
    """Name a question by its program and verb only (gh: the group and verb), never an argument that could hold a
    secret."""
    if isinstance(command, str) or not command:
        return "a shell command"
    program = re.sub(r"(?i)\.(exe|cmd|bat)$", "", os.path.basename(str(command[0]).replace("\\", "/")))
    words, rest = [], iter(str(word) for word in command[1:])
    for word in rest if program in ("git", "gh") else ():
        if word in ("-C", "-c"):
            next(rest, None)
        elif not word.startswith("-"):
            if not re.fullmatch(r"[a-z][a-z-]*", word):
                break
            words.append(word)
            if len(words) == (2 if program == "gh" else 1):
                break
    return " ".join([program, *words])


def ran_late(command, limit):
    """Keep the first question that ran into its own limit while the hook still had time, for the refusal's words."""
    deadline = CLOCK["deadline"]
    if CLOCK["late"] is None and limit and deadline is not None and time.monotonic() < deadline:
        CLOCK["late"] = f"{asked(command)}, {round(limit, 1):g} s"


SPENT = {}  # what the hook's seconds went on, by phase name: [seconds, calls]; "git" counts the processes it started


@contextlib.contextmanager
def phase(name):
    """Count the seconds a block takes under a name, for the line a timeout refusal carries."""
    began = time.perf_counter()  # not the deadline's clock: counting a phase never moves the budget
    try:
        yield
    finally:
        spent_in(name, time.perf_counter() - began)


def spent_in(name, seconds):
    """Add seconds, and one call, to a phase."""
    held = SPENT.setdefault(name, [0.0, 0])
    held[0] += seconds
    held[1] += 1


def spent_line():
    """Return where the hook's time went, the longest first (for example "git 12.3 s in 14 calls, reading 0.2 s"), or an
    empty text when nothing was counted."""
    parts = sorted(SPENT.items(), key=lambda item: -item[1][0])
    return ", ".join(f"{name} {seconds:.1f} s" + (f" in {calls} calls" if calls > 1 else "")
                     for name, (seconds, calls) in parts if seconds >= 0.05)


def check_clock():
    """Raise OutOfTime when the hook's deadline is spent: the splitter calls this as it works, so a command that takes
    too long to read is refused as one the gate cannot read, wherever the time ran out."""
    deadline = CLOCK["deadline"]
    if deadline is not None and time.monotonic() >= deadline:
        CLOCK["expired"] = True
        raise OutOfTime("the hook's time is used up while the command was being read")


CHECK_EVERY = 256  # units of work (a character, a piece of a command) between two looks at the hook's clock


WORK = [0]


def tick(weight=1):
    """Count units of reading work; every CHECK_EVERY of them look at the hook's clock, which raises OutOfTime when the
    time is spent (the command is then one the gate cannot read)."""
    WORK[0] += weight
    if WORK[0] >= CHECK_EVERY:
        WORK[0] = 0
        check_clock()


class TickingText(io.StringIO):
    """The text a shell lexer reads, one character at a time, counting each read against the hook's clock."""

    def read(self, size=-1):
        """Return the next characters, as StringIO does, after counting the read."""
        tick()
        return super().read(size)
