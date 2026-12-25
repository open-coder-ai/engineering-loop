"""The runs of the base, kept for a run's later checks while base commit, commands and environment stay the same."""
import hashlib
import json
import os

import loop_paths
import suite_clone
from loop_md import write_atomic

NOISE = ("_", "SHLVL", "PWD", "OLDPWD", "TRACEPARENT", "TRACESTATE")  # these differ from one call to the next
LARGEST = 4 * 1024 * 1024  # the digest of the loop's own files reads no larger one
PRINTED = 3000  # characters kept of what a runner that names its tests printed


def key(base, commands):
    """Return what a base run is of."""
    env = sorted(each for each in suite_clone.environment().items() if each[0] not in NOISE)
    return hashlib.sha256(json.dumps([base, list(commands), env]).encode("utf-8", "surrogateescape")).hexdigest()


def path(spec):
    """Return the run's file of the base runs, in the loop's home, where no session writes."""
    name = hashlib.sha256(os.path.realpath(spec).encode("utf-8", "surrogateescape")).hexdigest()[:24]
    return os.path.join(loop_paths.home(), "lean-base", name + ".json")


def known(spec, base, commands, pointer):
    """Return the kept runs the record points to, or None: then the base runs again."""
    if not pointer or pointer.get("key") != key(base, commands):
        return None
    try:
        with open(path(spec), "rb") as handle:
            data = handle.read(LARGEST + 1)
        if hashlib.sha256(data).hexdigest() != pointer.get("sha256"):
            return None
        runs = json.loads(data)["runs"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for run in runs:
        if run.get("tally") and run["tally"]["reds"] is not None:
            run["tally"]["reds"] = set(run["tally"]["reds"])
    return runs


def clean(run):
    """Say whether a run can stand for later checks: every test passed. A red one may be this computer's doing, and
    once that is set right its test must be held to again."""
    return run["ran"] and run["end"] == "pass" and not (run["loads"] or run.get("lacks") or run.get("cut"))


def keep(spec, base, commands, suite):
    """Keep the base's runs of every command and return the record's pointer to them, or None when they are not kept."""
    if suite is None or not all(clean(run) for run in suite.runs):
        return None
    runs = [{**run, "out": run["out"][-PRINTED:]} if run["read"] else run for run in suite.runs]
    text = json.dumps({"spec": os.path.realpath(spec), "runs": runs}, default=sorted)
    data = text.encode("utf-8")
    if len(data) > LARGEST:
        return None
    os.makedirs(os.path.dirname(path(spec)), exist_ok=True)
    write_atomic(path(spec), text)
    return {"key": key(base, commands), "sha256": hashlib.sha256(data).hexdigest()}
