"""The witness that a close security review was begun, kept in the loop's home beside the accepted rows.

`note_begun SPEC HEAD` (called by `begin` of the close agent, collect_run_summary_agent) records the spec folder and
the head in close-review-accepted.json under "begun": the file the gate already refuses to every command and file
tool, so an agent cannot delete or edit it. It only adds that folder's entry under "begun": the accepted rows (every
other key) are written back as they were read, and a record it cannot read is never overwritten. `begun SPEC` lists
the heads noted for a spec folder; a run log that lost its begin record is then refused, not passed. An unreadable
record raises ValueError or TypeError.
"""
import json
import os

import gate_records
import loop_paths
import person_step
from loop_paths_records import sandbox_held
from person_step_lock import record_text

KEY = "begun"
AGENT, TASK = "close-security-reviewer-agent", "close"  # the run whose begin is noted


def path():
    """Return the file in the loop's home that keeps the witness (the accepted rows' file)."""
    return os.path.join(loop_paths.home(), gate_records.ACCEPT_RECORD)


def held():
    """Return the whole record ({} when none was written); raise ValueError or TypeError when it is unreadable."""
    try:
        text = record_text(path())
        if text is None:
            return {}
        record = json.loads(text)
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f"{gate_records.ACCEPT_RECORD} in the loop's home cannot be read ({error})") from error
    if not isinstance(record, dict) or not isinstance(record.get(KEY, {}), dict):
        raise TypeError(f"{gate_records.ACCEPT_RECORD} is not a record of accepted rows")
    return record


def begun(spec_dir):
    """Return the heads a close review was begun for in this spec folder, as noted in the loop's home; in the gate, also
    as a dry run's own loop home notes them (dry_run.py exec may have begun it there; a note can only add a rule)."""
    heads = held().get(KEY, {}).get(os.path.realpath(spec_dir), [])
    home, record = loop_paths.home(), gate_records.ACCEPT_RECORD
    more = sandbox_held(home, record, KEY, spec_dir) if loop_paths.SANDBOX_LINKS else None
    if not isinstance(heads, list) or not isinstance(more or [], list):
        raise TypeError(f"{gate_records.ACCEPT_RECORD} is not a record of accepted rows")
    return heads + [head for head in more or [] if head not in heads]


def note_begun(spec_dir, head):
    """Note that a close review of head was begun in this spec folder; only its entry under "begun" changes."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):  # read, change and write under one lock
        record = held()
        heads = record.setdefault(KEY, {}).setdefault(os.path.realpath(spec_dir), [])
        if head not in heads:
            heads.append(head)
            person_step.write_file(path(), record, gate_records.ACCEPT_RECORD)
