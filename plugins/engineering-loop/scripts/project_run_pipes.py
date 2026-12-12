"""Capped reads of a child process's pipes (moved unchanged out of project_run.py)."""
import os

MAX_OUTPUT = 16 * 1024 * 1024


def keep(sink, data):
    """Append data to sink up to MAX_OUTPUT bytes in all; what comes past the cap is read and dropped."""
    room = MAX_OUTPUT - sum(len(part) for part in sink)
    if room > 0:
        sink.append(data[:room])


def read_into(pipe, sink):
    """Read a pipe into sink until end of file, or until it is closed under the reader (a thread's loop)."""
    raw = getattr(pipe, "buffer", pipe)
    raw = getattr(raw, "raw", raw)  # one read call returns what is there now, not a full buffer
    while True:
        try:
            data = raw.read(65536)
        except (OSError, ValueError):
            return
        if not data:
            return
        keep(sink, data)
