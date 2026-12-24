"""The hook's time: the words of a refusal for time, a later check's own seconds, and the last net, which gives one
answer before the client's time is up, whatever the judging does.

The net is a thread's timer, so it cannot act while the interpreter is held (one long regular expression or one long
call in C), before hook() starts (python's own start and the imports), or while the whole process gets no time.
"""
import contextlib
import io
import json
import os
import sys
import threading
import time

import gate_agents
import loop_paths
from gate_base import CLOCK, HOOK_SECONDS, spent_line

LAST_NET_SECONDS = HOOK_SECONDS - 10  # the client's limit, less the time to start python and to read the answer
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


def refusal(reason):
    """Return the text of a refusal in the form the asking agent reads (gate_rules.deny's)."""
    agent = gate_agents.STATE["agent"]
    if gate_agents.named(agent):
        return gate_agents.refusal(agent, reason)
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision})


def answered(judging):
    """Run the hook's judging and write what it answered. After LAST_NET_SECONDS write the answer it has, else a
    refusal, and end the process: whoever writes first, holding the lock, is the only one who writes."""
    out, held, lock, written = sys.stdout, io.StringIO(), threading.Lock(), []

    def write(text):
        """Write the one answer, unless it was written."""
        if not written:
            written.append(True)
            out.write(text)
            out.flush()

    def late():
        """End the process with an answer; exit 2, which blocks, when it cannot be written."""
        with lock:
            if written:
                return
            code = 2
            try:
                write(held.getvalue() or refusal(
                    f"Engineering loop: refused. The gate did not finish checking this command within "
                    f"{LAST_NET_SECONDS} s. {TIMEOUT_ADVICE}") + "\n")
                code = 0
            finally:
                os._exit(code)

    timer = threading.Timer(LAST_NET_SECONDS, late)
    timer.daemon = True
    timer.start()
    try:
        with contextlib.redirect_stdout(held):
            return judging()
    finally:
        with lock:
            write(held.getvalue())
        timer.cancel()
