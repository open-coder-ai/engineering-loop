"""The witness that a close security review was begun, kept in the loop's home.

`note_begun SPEC HEAD` (called by `begin` of the close agent, collect_run_summary_agent) records the spec folder and
the head in close-review-begun.state.json in the loop's home. A name ending in .state.json is one the gate already
refuses to every command and file tool (gate_records.RECORDS), so an agent cannot delete or edit it, and the file
is never the accepted rows' file. `begun SPEC` lists the heads noted for a spec folder; a run log that lost its
begin record is then refused, not passed. An unreadable record raises ValueError or TypeError.
"""
import json
import os

import loop_paths
import person_step
from loop_md import read_text

NAME = "close-review-begun.state.json"  # in the loop's home; a .state.json name is protected by gate_records.RECORDS
AGENT, TASK = "close-security-reviewer-agent", "close"  # the run whose begin is noted


def path():
    """Return the file in the loop's home that keeps the witness."""
    return os.path.join(loop_paths.home(), NAME)


def held():
    """Return the record, {spec folder: [heads]} ({} when none was written); raise ValueError or TypeError when it is
    unreadable."""
    if not os.path.exists(path()):
        return {}
    try:
        record = json.loads(read_text(path()))
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f"{NAME} in the loop's home cannot be read ({error})") from error
    if not isinstance(record, dict) or not all(isinstance(heads, list) for heads in record.values()):
        raise TypeError(f"{NAME} is not a record of begun close reviews")
    return record


def begun(spec_dir):
    """Return the heads a close review was begun for in this spec folder, as noted in the loop's home."""
    return held().get(os.path.realpath(spec_dir), [])


def note_begun(spec_dir, head):
    """Note that a close review of head was begun in this spec folder; only this folder's entry changes."""
    record = held()
    heads = record.setdefault(os.path.realpath(spec_dir), [])
    if head not in heads:
        heads.append(head)
        person_step.write_file(path(), record, NAME)
