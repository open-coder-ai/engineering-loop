"""The hook's one way to answer, and its last net: an answer before the client stops waiting for one."""
import os
import sys
import threading

SECONDS = 50  # the client stops a hook at 60 s, and some then run the command
LATE = ("Engineering loop: refused. The gate could not finish in {seconds:g} s, so the command was not judged: split "
        "it into shorter ones, or name the files instead of a pattern.")
LOCK = threading.RLock()
STATE = {"said": False}


def say(text):
    """Print the hook's answer and note that one was given."""
    with LOCK:
        STATE["said"] = True
        print(text, flush=True)


def armed(render):
    """Start the net and return its timer: after SECONDS it writes render(reason), the refusal in the agent's form,
    unless an answer was given, and ends the process. It cannot act while one call holds the interpreter (a long
    regular expression)."""
    STATE["said"] = False
    stream, seconds = sys.stdout, SECONDS

    def fire():
        with LOCK:  # held to the end: nothing is written behind this
            if not STATE["said"]:
                print(render(LATE.format(seconds=seconds)), file=stream, flush=True)
            os._exit(0)
    timer = threading.Timer(seconds, fire)
    timer.daemon = True
    timer.start()
    return timer
