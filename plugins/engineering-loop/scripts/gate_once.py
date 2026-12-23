"""Answers the gate asks for again and again, kept while one hook call runs and never after it."""
import os

import gate_readings
from gate_base_clock import check_clock

CACHE = None  # a dict while one hook call runs (loop_gate_hook sets and drops it)


def once(key, compute):
    """Return compute(), asked once for this key while the hook's call runs; a kept answer still looks at the clock."""
    if CACHE is None:
        return compute()
    if key not in CACHE:
        CACHE[key] = compute()
    else:
        check_clock()
    return CACHE[key]


def split_once(split, text, windows):
    """Return split(text, windows), or the text's blank-separated parts when its quoting cannot be read."""
    def compute():
        try:
            return tuple(split(text, windows))
        except ValueError:
            return tuple(text.split())
    return list(once(("words", text, windows), compute))


def reading():
    """Return what besides the files shapes a kept answer: the environment, the current folder and the reading mode."""
    held = getattr(os.environ, "_data", os.environ)  # the raw mapping: a changed variable, at a fraction of the cost
    return tuple(held.items()), os.getcwd(), gate_readings.READING["git_bash"]


def place_reading():
    """Return what besides the files shapes a resolved path: the current folder and the home variables."""
    env = os.environ.get
    return os.getcwd(), env("HOME"), env("USERPROFILE"), gate_readings.READING["git_bash"]


def resolved(path):
    """Return os.path.realpath(path) for this exact text from this current folder."""
    return once(("real", path, os.getcwd()), lambda: os.path.realpath(path))
