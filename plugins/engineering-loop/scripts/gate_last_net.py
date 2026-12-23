"""The hook's last net: one answer before the client's time is up, whatever the judging does.

It is a thread's timer, so it cannot act while the interpreter is held (one long regular expression or one long
call in C), before hook() starts (python's own start and the imports), or while the whole process gets no time.
"""
import contextlib
import io
import json
import os
import sys
import threading

import gate_agents
from gate_base import HOOK_SECONDS, TIMEOUT_ADVICE

LAST_NET_SECONDS = HOOK_SECONDS - 10  # the client's limit, less the time to start python and to read the answer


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
