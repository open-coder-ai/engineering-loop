"""The time limit of scrub_content.py: the refusal, the deadline and the clock checks."""
import itertools
import time

MAX_SECONDS = 5  # of CPU time: a busy machine slows a scrub down, it does not make the input harder
MAX_WALL_SECONDS = 8  # however busy the machine, a scrub ends by then
CLOCK_STEPS = 1024  # loop steps (or characters) between two clock checks: one check per step costs more than it


class Refused(Exception):
    """The input cannot be scrubbed with certainty, so nothing is passed through."""


DEADLINE = [None]  # (CPU time, wall time) by which the scrub refuses, or None for no limit
cpu_clock, wall_clock = time.process_time, time.monotonic  # module names, so a test can set the time


def check_clock():
    """Refuse when the scrub has run past its time limit; called inside every long loop."""
    if DEADLINE[0] is None:
        return
    cpu_end, wall_end = DEADLINE[0]
    if cpu_clock() > cpu_end:
        raise Refused(f"used over {MAX_SECONDS} seconds of CPU time")
    if wall_clock() > wall_end:
        raise Refused(f"took over {MAX_WALL_SECONDS} seconds")


def clocked(items):
    """Return the items of a loop over the input, checking the clock before each CLOCK_STEPS of them."""
    rest = iter(items)

    def chunks():
        """Yield the items CLOCK_STEPS at a time, after a clock check."""
        while True:
            check_clock()
            chunk = list(itertools.islice(rest, CLOCK_STEPS))
            if not chunk:
                return
            yield chunk
    return itertools.chain.from_iterable(chunks())
