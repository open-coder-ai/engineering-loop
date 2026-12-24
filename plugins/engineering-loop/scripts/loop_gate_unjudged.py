"""What the hook answers when judging a call failed: a refusal where the loop judges, else only the cheap checks."""
import time

import gate_has_project
from gate_base import CLOCK, spent_line
from gate_gitrepo import watching_command
from gate_hooks import HOOK_BUDGET
from loop_gate_hookio import FILE_TOOLS

TIMEOUT_ADVICE = ("Do not send this command again: the same command takes the same time. Write the text it carries "
                  "(a heredoc body or a long argument) to a file with the Write tool and pass the file (a path, or "
                  "stdin from it with <), or split the command into shorter ones.")
CHEAP_SECONDS = 5  # the clock of the checks asked after a judging that failed


def spent_note():
    """Return the words that say where the hook's time went, for a timeout refusal (empty when nothing was counted)."""
    line = spent_line()
    return f" Where the hook's {HOOK_BUDGET} s went: {line}." if line else ""


def late_note():
    """Return the words for a refusal where one question ran into its own limit and the hook's time is not spent, else
    "": sending the command again may then answer."""
    late, deadline = CLOCK["late"], CLOCK["deadline"]
    if not late or deadline is None or time.monotonic() >= deadline:
        return ""
    return (f"One question the gate asked did not answer in time ({late}), so it could not finish checking. Try the "
            "command once more; if it stays so, run the question yourself and see why.")


def failed_judging(error, command, repo, tool, guarded):
    """Return (reason, timed out, unjudged) for a judging that raised. What is still asked after it gets a clock of its
    own. `unjudged` is a call in a folder the loop does not judge: it passes, but only after the hook's cheap checks."""
    spent, late = bool(CLOCK["expired"]), late_note()
    CLOCK.update(deadline=time.monotonic() + CHEAP_SECONDS, expired=False)
    missing = isinstance(error, gate_has_project.AddOnMissing)  # never a reason to let a call through
    must = guarded or missing or isinstance(error, (RecursionError, MemoryError))
    if tool not in FILE_TOOLS and not (must or watching_command(command, repo)):
        return "", False, True
    if missing:
        return f"Engineering loop: refused. {error}", spent, False
    if late:
        return f"Engineering loop: refused. {late}", spent, False
    return ("Engineering loop: refused. The gate could not finish checking this command "
            f"({type(error).__name__}: {error}). Where the loop judges commits, what it cannot check it refuses. "
            + (TIMEOUT_ADVICE + spent_note() if spent else "Run it again, or ask a person.")), spent, False
