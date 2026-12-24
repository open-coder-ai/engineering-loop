"""The real facts, made slow or dead on demand: the knobs a test puts in the loop's home."""
import os
import time

import lean_facts_real

blocking = lean_facts_real.blocking


def _setting(name):
    """Return the number a test put in the loop's home, else 0."""
    path = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], name)
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        return float(handle.read())


def take(ctx, said=None):
    """Count the call, wait or die as asked, then take the real facts."""
    time.sleep(_setting("facts-late"))  # started and holding its lock, but not yet here when a short wait ends
    with open(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "taken"), "a", encoding="utf-8") as handle:
        handle.write("x")
    until = time.monotonic() + 60
    while _setting("facts-quiet") and time.monotonic() < until:  # at work, and nothing to report yet
        time.sleep(0.05)
    if said:
        said("the named tests ran")
    time.sleep(_setting("facts-sleep"))
    if _setting("facts-die"):
        raise SystemExit("the facts ended without a result")
    return lean_facts_real.take(ctx, said)
