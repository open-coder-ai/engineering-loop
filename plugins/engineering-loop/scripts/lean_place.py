"""A run's neutral place in the loop's home: what a helper is called with, so no word of the work stands in a call.

The folder is named by a number made from the spec folder's path. It holds that path and the files a helper is told
to read; the run-log hook finds the run by it (`real`). Only the program writes there: the gate refuses a session."""
import hashlib
import os
import re

import loop_paths
from loop_md import read_text, write_atomic

RUNS, SPEC = "runs", "spec"
NUMBER = re.compile(r"[0-9a-f]{12}\Z")


def folder(spec_dir):
    """Return the run's neutral folder, with forward slashes, made when it is not there."""
    spec = os.path.realpath(spec_dir)
    number = hashlib.sha256(spec.encode("utf-8", "surrogateescape")).hexdigest()[:12]
    place = os.path.join(loop_paths.home(), RUNS, number)
    os.makedirs(place, exist_ok=True)
    note = os.path.join(place, SPEC)
    if not os.path.isfile(note):
        write_atomic(note, spec)
    return place.replace("\\", "/")


def real(value):
    """Return the spec folder a neutral folder stands for, else the value as it is."""
    place = os.path.realpath(value)
    top = os.path.realpath(os.path.join(loop_paths.home(), RUNS))
    note = os.path.join(place, SPEC)
    ours = os.path.normcase(os.path.dirname(place)) == os.path.normcase(top) and NUMBER.match(os.path.basename(place))
    return read_text(note).strip() if ours and os.path.isfile(note) else value
