"""Shared constants, errors, the clock and the git and file readers of the loop gate."""
import contextlib
import fnmatch
import json
import os
import re
import subprocess
import time

import loop_paths
import loop_run_ended
from gate_base_clock import (  # noqa: F401
    CannotCheck, OutOfTime, DryRun, CLOCK, SPENT, check_clock, CHECK_EVERY, WORK, tick, TickingText, phase, spent_in,
    spent_line, ran_late,
)
from gate_base_consts import (  # noqa: F401
    LOOP_FILE, UNREAD_REF, BUILT, ENV_SET, COMMAND_ENV, UNPARSED, STDIN_PUSH, STDIN_CONFIG, STDIN_GIT, POSITIONAL,
    CARRIED, XARGS_SHELL, STEP_ENV, SCRIPT, EXPANSION, GITWORD, WRAPPED, BRACES, CURRENT, PUSH_LIKE, PR_LINK,
    HOOKS_REFUSAL, ZEROS, COMMIT_VALUES, SCRIPT_DEPTH, ALIAS_DEPTH, HOOK_VERSION, UNREADABLE, SHELLS, GIT_VALUE_FLAGS,
    WRITE_OUT,
    WINDOWS, REDIRECTED, BARE_REFUSAL, UNREAD_WORD, EVAL_WORD, NETWORK_WORDS, UNREADABLE_INPUT, WRITE_VALUES,
    COMMIT_LONG_VALUES, SPECS_FILES, STATE_FILES, SPEC_STATE_FILES, STATE_REFUSAL, HOOK_SECONDS,
    GH_VALUE_FLAGS, EDIT_VALUE_FLAGS, MERGE_VALUE_FLAGS,
)
from gate_base_git import (  # noqa: F401
    git, head_branch, names, item_number, spec_folder, specs_paths, committed_file, subprocess_ok,
)
from gate_base_files import read, write_json_atomically  # noqa: F401


TIMEOUT_ADVICE = ("Do not send this command again: the same command takes the same time. Write the text it carries "
                  "(a heredoc body or a long argument) to a file with the Write tool and pass the file (a path, or "
                  "stdin from it with <), or split the command into shorter ones.")


def spent_note(budget):
    """Return the words that say where the hook's time went, for a timeout refusal (empty when nothing was counted)."""
    line = spent_line()
    return f" Where the hook's {budget} s went: {line}." if line else ""


def late_note():
    """Return the words for a refusal where one question ran into its own limit and the hook's time is not spent, else
    "": sending the command again may then answer."""
    late, deadline = CLOCK["late"], CLOCK["deadline"]
    if not late or deadline is None or time.monotonic() >= deadline:
        return ""
    return (f"One question the gate asked did not answer in time ({late}), so it could not finish checking. Try the "
            "command once more; if it stays so, run the question yourself and see why.")


@contextlib.contextmanager
def more_time(seconds):
    """Give a check that must still be asked at least these seconds, though the hook's own time may be spent."""
    held, kept = dict(CLOCK), list(loop_paths.DEADLINE)
    CLOCK.update(deadline=max(CLOCK["deadline"] or 0, time.monotonic() + seconds), expired=False, late=None)
    loop_paths.DEADLINE[:] = [CLOCK["deadline"]]
    try:
        yield
    finally:
        CLOCK.update(held)
        loop_paths.DEADLINE[:] = kept


class RefMatcher:
    """A loop branch ref: an optional prefix, then loop/ and a name.

    A name the one grammar (loop_paths.FEATURE_BRANCH) takes gives that grammar's name. Any other name under loop/ is
    still a loop branch, read as the text after loop/: it is judged as strictly as one, never skipped as a non-loop
    branch (loop/X, loop/003-Foo_bar, loop/-x, loop/ alone).
    """

    def __init__(self, prefix, whole=False):
        self.prefix, self.whole = prefix, whole

    def match(self, text):
        """Return a match whose group(1) is the name after loop/ (the whole loop/[name] ref when whole), else None."""
        found = self.prefix.match(text)
        rest = text[found.end():] if found else ""
        named = loop_paths.FEATURE_BRANCH.match(rest)
        if not named and not rest.startswith("loop/"):
            return None
        return Named(rest if self.whole else named.group(1) if named else rest[len("loop/"):])


class Named:
    """What RefMatcher.match returns: group(1) is the name, or the whole ref."""

    def __init__(self, text):
        self.text = text

    def group(self, number=0):
        """Return the name or ref."""
        return self.text


BRANCH = RefMatcher(re.compile(r"^"))  # loop/[feature], legacy loop/[nnn]-[slug], and any other name under loop/


LOOP_PREFIX = RefMatcher(re.compile(r"^(?:refs/heads/|heads/)?"), whole=True)


LOOP_REF = RefMatcher(re.compile(r"^(?:[\w.-]+:)?"), whole=True)


RUN_PROCESS = loop_run_ended.bounded(subprocess.run)


SECRET_FILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "secret_files.json")


def run_in_time(*args, **kwargs):
    """Run a process as subprocess.run does, but never past the hook's deadline; a spent clock stops the call."""
    deadline, limit = CLOCK["deadline"], kwargs.get("timeout")
    if deadline is not None:
        left = deadline - time.monotonic()
        if left <= 0:
            CLOCK["expired"] = True
            raise OutOfTime("the hook's time is used up")
        kwargs["timeout"] = min(kwargs.get("timeout") or left, left)
    command = args[0] if args else kwargs.get("args")

    def end(ok=True):
        """Nothing to end: no snapshot was made."""
    if isinstance(command, (list, tuple)) and command:  # git, or a program run in a specs repo, only as loop_paths says
        made = set(loop_paths.SNAPSHOTS)
        try:  # the wait for the lock and the snapshot count against the time this call has
            with phase("private git folder and lock"), loop_paths.within_deadline(kwargs.get("timeout") or 3600):
                argv, env = loop_paths.harden(command, kwargs.get("cwd"), kwargs.get("env"), snapshot=True)
        except subprocess.TimeoutExpired:
            ran_late(command, limit)
            CLOCK["expired"] = True
            raise
        end = loop_paths.ender(made)
        args, kwargs = (argv, *args[1:]) if args else args, {**kwargs, "env": env, **({} if args else {"args": argv})}
    try:
        with phase("git and other programs"):
            done = RUN_PROCESS(*args, **kwargs)
    except BaseException as error:
        end(False)
        if isinstance(error, subprocess.TimeoutExpired):
            ran_late(command, limit)
            CLOCK["expired"] = True
        raise
    end(True)
    return done


class within:
    """For the length of a with block, every process any script of the gate starts is held to a deadline."""

    def __init__(self, seconds):
        """Keep how long the block may take."""
        self.seconds = seconds

    def __enter__(self):
        """Start the clock and put the bounded runner in place of subprocess.run."""
        self.before = subprocess.run
        CLOCK.update(deadline=time.monotonic() + self.seconds, expired=False, late=None)
        SPENT.clear()
        loop_paths.DEADLINE.append(CLOCK["deadline"])  # the lock waits and snapshots of the questions count too
        loop_paths.ON_EXPIRY.append(self.mark)
        subprocess.run = run_in_time
        return CLOCK

    @staticmethod
    def mark(until):
        """Note that the hook's own time is spent when the deadline that ran out is the hook's (a question that swallows
        the TimeoutExpired as "no answer" must not read as an answer)."""
        if CLOCK["deadline"] is not None and until >= CLOCK["deadline"]:
            CLOCK["expired"] = True

    def __exit__(self, *_):
        """Put subprocess.run back and stop the clock."""
        subprocess.run = self.before
        loop_paths.ON_EXPIRY.remove(self.mark)
        loop_paths.DEADLINE.pop()
        CLOCK.update(deadline=None, expired=False, late=None)


def loop_branch(repo):
    """Return the name after loop/ when the repo is on a loop/[feature] or loop/[nnn]-[slug] branch, else None."""
    found = BRANCH.match(head_branch(repo))
    return found.group(1) if found else None


def secret_names():
    """Return (names, exceptions, regexes) from secret_files.json, or stop the check when it cannot be read."""
    try:
        with open(SECRET_FILES, encoding="utf-8") as handle:
            data = json.load(handle)
        listed, excepted, expressions = data["names"], data["except"], data.get("regex", [])
        if not all(isinstance(item, str) for item in listed + excepted + expressions):
            raise TypeError("patterns must be strings")
        for expression in expressions:
            re.compile(expression)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, re.error) as error:
        raise CannotCheck(f"{SECRET_FILES} cannot be read as the list of secret file names: {error}") from error
    return listed, excepted, expressions


def secret_paths(paths):
    """Return the paths whose base name looks like a secret (any case), the example and template names excepted."""
    patterns, excepted, expressions = secret_names()
    found = []
    for path in dict.fromkeys(paths):
        name = path.rsplit("/", 1)[-1].lower()
        if (any(fnmatch.fnmatchcase(name, pattern.lower()) for pattern in patterns)
                or any(re.search(expression, name) for expression in expressions)) and not any(
                fnmatch.fnmatchcase(name, pattern.lower()) for pattern in excepted):
            found.append(path)
    return found


def secret_refusal(found, when):
    """Return the refusal for secret-looking files, as a list: when says how the files would get in."""
    if not found:
        return []
    try:
        spelt = ", ".join(secret_names()[1])
    except CannotCheck:
        spelt = ""
    return [f"secret files: {', '.join(sorted(found))} {when} and look like secrets (keys, credentials, .env files). "
            "Unstage or remove them; a person may commit one outside the loop, or it gets a name not on the list."
            + (f" A file of placeholder values is not refused when it is named {spelt}." if spelt else "")]
