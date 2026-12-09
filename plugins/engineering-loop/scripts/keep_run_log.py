"""Write the kept run log: only fixed fields with strict values from .run/run-log.jsonl, never free text."""
import argparse
import json
import os
import re
import sys
import tempfile

from loop_md import stop

WORD = re.compile(r"[a-z]{2,20}(?:-[a-z]{2,20}){0,3}\Z")
TIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\Z")
TASK = re.compile(r"T\d{1,3}\Z")
COUNT = re.compile(r"(?:0|[1-9]\d{0,8})\Z")
WORDS = ("kind", "stage", "agent")
COUNTS = ("actual", "blocking", "code_added", "code_removed", "count", "declared", "non_blocking", "reproduced",
          "rounds", "security_routed", "sent_back", "stood", "test_added", "test_removed", "tokens", "total",
          "withdrawn")
KEPT = tuple(sorted(WORDS + COUNTS + ("task", "time", "wrong_report")))


def refused(number, field):
    """Stop with one line that names the line and the field, never the value."""
    stop(f"run-log.jsonl line {number}: field {field} is not a plain value of its kind; the log was not kept")


def fits(field, value):
    """Say whether a value is of the plain kind its field allows."""
    if field == "wrong_report":
        return value is True
    if field in COUNTS:
        return isinstance(value, int) and not isinstance(value, bool) and COUNT.match(str(value)) is not None
    pattern = TIME if field == "time" else TASK if field == "task" else WORD
    return isinstance(value, str) and pattern.match(value) is not None


def project(number, event):
    """Return the whitelisted fields of one event, each checked, and stop on a value that does not match."""
    if not isinstance(event, dict) or not isinstance(event.get("kind"), str):
        stop(f"run-log.jsonl line {number} is not a record with a kind; the log was not kept")
    kept = {}
    for field in KEPT:
        if field in event:
            if not fits(field, event[field]):
                refused(number, field)
            kept[field] = event[field]
    return kept


def keep(spec_dir):
    """Write [spec-folder]/run-log.jsonl from .run/run-log.jsonl, all or nothing, and return the record count."""
    source = os.path.join(spec_dir, ".run", "run-log.jsonl")
    try:
        with open(source, encoding="utf-8") as handle:
            lines = [line for line in handle.read().splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError):
        stop("the run log cannot be read; it was not kept")
    rows = []
    for number, line in enumerate(lines, 1):
        try:
            event = json.loads(line)
        except ValueError:
            stop(f"run-log.jsonl line {number} is not JSON; the log was not kept")
        rows.append(json.dumps(project(number, event), sort_keys=True) + "\n")
    handle, temporary = tempfile.mkstemp(dir=spec_dir, prefix=".tmp-keep-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write("".join(rows))
        os.replace(temporary, os.path.join(spec_dir, "run-log.jsonl"))
    except OSError:
        if os.path.exists(temporary):
            os.remove(temporary)
        stop("the kept log cannot be written; it was not kept")
    return len(rows)


def main(argv):
    """Keep the log of the spec folder named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder whose .run/run-log.jsonl is kept as run-log.jsonl")
    args = parser.parse_args(argv)
    print(f"kept: {keep(args.spec_dir)} record(s) in {os.path.join(args.spec_dir, 'run-log.jsonl')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
