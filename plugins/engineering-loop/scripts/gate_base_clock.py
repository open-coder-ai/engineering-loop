"""The loop gate's errors and the hook's clock."""
import io
import time


class CannotCheck(Exception):
    """The gate could not read what it needs, so it has no verdict."""


class OutOfTime(Exception):
    """The hook used the time it was given; it refuses what it could not finish checking."""


class DryRun(str):
    """A refusal that comes from a dry run's containment, so the hook can say the dry run refused it."""


CLOCK = {"deadline": None, "expired": False}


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
