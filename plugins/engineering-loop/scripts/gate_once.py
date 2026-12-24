"""Answers the gate asks for again and again, kept while one hook call runs and never after it."""
import contextlib
import functools
import os

import gate_readings
from gate_base_clock import check_clock, phase

CACHE = None  # a dict while one hook call runs (loop_gate_hook sets and drops it)
JUDGED = None  # a dict while one command is judged: what the settings reader was answered, never across two


def once(key, compute):
    """Return compute(), asked once for this key while the hook's call runs; a kept answer still looks at the clock."""
    if CACHE is None:
        return compute()
    if key not in CACHE:
        CACHE[key] = compute()
    else:
        check_clock()
    return CACHE[key]


def asked_once(ask):
    """Return ask(folder, *args), a read, asked once while one command is judged (gate_first's answers count). A call
    that raises keeps nothing; a kept answer still looks at the clock; the next command asks again."""
    @functools.wraps(ask)
    def answer(folder, *args):
        if JUDGED is None:
            return ask(folder, *args)
        key = (folder, args, os.getcwd())
        if key not in JUDGED:
            JUDGED[key] = ask(folder, *args)
        else:
            check_clock()
        return JUDGED[key]
    return answer


@contextlib.contextmanager
def judgement(folder):
    """Keep the settings reader's answers for one judged command, and take the first look at its folder."""
    global JUDGED
    import gate_first  # it reads through gate_confread, which imports this module
    JUDGED = {}
    try:
        with phase("reading where the repo is"):
            gate_first.look(folder)
        yield
    finally:
        JUDGED = None


def placed(folder, lines):
    """Return (git dir, common git dir, the top git reports, the top the .git folder sits in) from rev-parse's lines:
    the git folder, the common one (it may be relative) and, in a work tree, the top."""
    gitdir, common = os.path.realpath(lines[0]), os.path.realpath(os.path.join(folder, lines[1]))
    main = os.path.dirname(common) if os.path.basename(common).casefold() == ".git" else None
    top = os.path.realpath(lines[2]) if len(lines) > 2 and lines[2] else main
    return gitdir, common, top, main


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
