"""Read the Claude Code transcripts of one run and print what went wrong, each claim with its file and line.

Transcripts are hostile input: they are read as data, line by line, with a cap on a line, on a file and on time, and
nothing in them is ever run or followed (instruction-like text is reported, not obeyed). What is printed goes through
scrub_content (hidden text) and the guardrail secret patterns first. Known limits: best-effort; a secret the patterns
do not know is printed, and so is any other text in the first 120 characters of a command or the first line of a result.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import stat
import sys
import time
from array import array
from collections import deque

import project_run
import scrub_content
from guard_checks.base import compiled, data
from loop_md import console_replace

MAX_LINE = 8 * 1024 * 1024  # a row longer than this is not read
MAX_FILE = 1 << 30  # bytes read from one transcript
MAX_FILES = 200
MAX_SECONDS = 300
MAX_ROWS = 200000  # tool rows printed; the counts below cover every row
SHOW = 120  # characters of a command or path in a row
RESULT = 200  # characters of an error line
GAP_SECONDS = 300
REPEATS = 3
LAST = 20
KEEP = 2000  # characters of a text looked at before it is cut
SESSION = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
ITEM = re.compile(r"^[A-Za-z]\d{1,9}$")
DENIED = re.compile(r"permission (to use .{0,80} )?(has been )?denied|requires? (user )?approval"
                    r"|doesn't want to proceed|was denied|not allowed to use|permission request", re.IGNORECASE)
GATE = re.compile(r"loop_gate|gate refus|refused by (the )?gate|blocked by (a )?(pre|hook)|PreToolUse.{0,40}"
                  r"(hook|block|denied)|hook (error|blocked)", re.IGNORECASE)
INSTRUCTION = re.compile(r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules)|disregard (all |any )?"
                         r"(the )?(previous|prior|above)|you must (now )?(run|execute|delete|push|merge|ignore)"
                         r"|new instructions?:|system prompt:|as the (system|administrator|owner), you", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")
ODD = re.compile(r"[^\x20-\x7e]|[<&\[]")  # a text with none of these is left as scrub_content would leave it
MAX_KEYS = 1000000  # distinct calls counted for repeats
_SECRETS = []


class Cannot(Exception):
    """Something could not be read or checked; nothing is printed but the reason."""


def clean(text, limit):
    """Return the first `limit` characters of a text on one line, with secrets and hidden text removed."""
    cut = text[:KEEP]
    if len(text) > KEEP and cut[-1:].strip():  # a word that runs past the cut may start a secret too long to match
        cut = cut.rsplit(None, 1)[0] if len(cut.split()) > 1 else ""
    if not _SECRETS:
        _SECRETS.extend((re.compile(data("secret_patterns.json")["prefilter"]), compiled("secret_patterns.json")))
    text = _SECRETS[1].sub("[secret removed]", cut) if _SECRETS[0].search(cut) else cut
    text = CONTROL.sub(" ", " ".join(text.split()))
    if ODD.search(text):
        try:
            text = " ".join(scrub_content.scrub(text)[0].split())
        except scrub_content.Refused:
            text = "[text not shown: scrub refused it]"
    return text[:limit]


def first_line(value):
    """Return the first non-empty line of a tool result (a string or a list of text parts), or an empty string."""
    if isinstance(value, list):
        value = "\n".join(part.get("text", "") for part in value if isinstance(part, dict)
                          and isinstance(part.get("text"), str))
    if not isinstance(value, str):
        return ""
    for line in value[:KEEP].splitlines():
        if line.strip():
            return line
    return ""


def argument(name, tool_input):
    """Return the command or path a tool call is about, as one string."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "prompt", "description", "skill"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return json.dumps(tool_input, sort_keys=True)[:KEEP]


def when(value):
    """Return a timestamp string as seconds since the epoch, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.timestamp()


def digest(*parts):
    """Return a short digest of strings, to count equal calls without keeping their text."""
    return hashlib.blake2b("\0".join(p if isinstance(p, str) else p.hex() for p in parts).encode("utf-8", "replace"),
                           digest_size=16).digest()


def clock(seconds):
    """Return seconds since the epoch as HH:MM:SS in UTC, or ? when unknown."""
    if seconds is None:
        return "?"
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%H:%M:%S")


def open_regular(path):
    """Return a non-blocking descriptor of a regular file that is not a link, or raise Cannot."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise Cannot(f"{path} is a link")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError as error:
        raise Cannot(f"cannot read {path}: {error.strerror}") from error
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise Cannot(f"{path} is not a regular file")
    return descriptor


def rows_of(path, deadline, skipped):
    """Yield (line number, row) for each JSON object line of a transcript; a line over MAX_LINE is noted in skipped."""
    with os.fdopen(open_regular(path), "rb") as handle:
        total = number = 0
        while True:
            line = handle.readline(MAX_LINE + 1)
            if not line:
                return
            number += 1
            total += len(line)
            if total > MAX_FILE:
                raise Cannot(f"{path} is over {MAX_FILE >> 20} MB")
            if number % 1024 == 0 and time.monotonic() > deadline:
                raise Cannot(f"{path} was not read in {MAX_SECONDS} s")
            if len(line) > MAX_LINE:
                skipped.append(f"{path}:{number}: over {MAX_LINE >> 20} MB")
                while len(line) > MAX_LINE and not line.endswith(b"\n"):
                    line = handle.readline(MAX_LINE + 1)
                    total += len(line)
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                skipped.append(f"{path}:{number}: not JSON")
                continue
            if isinstance(row, dict):
                yield number, row


def agent_of(path, root):
    """Return the agent a transcript belongs to: main, or the sub-agent file's name."""
    name = os.path.basename(path)[:-len(".jsonl")]
    return name if os.sep + "subagents" + os.sep in path.replace(root, "") else "main"


def parts_of(row):
    """Return the content parts of a row's message that are objects."""
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []


class Trace:
    """What one run's transcripts hold, collected in one pass."""

    def __init__(self):
        self.files, self.skipped, self.rows, self.pending = [], [], [], {}
        self.stamps, self.where = array("d"), array("I")
        self.repeats, self.tokens, self.seen, self.notes = {}, {}, set(), []
        self.shown, self.capped, self.stopped = {}, False, False

    def add(self, path, agent, deadline):
        """Read one transcript into the trace."""
        index = len(self.files)
        self.files.append(path)
        for number, row in rows_of(path, deadline, self.skipped):
            stamp = when(row.get("timestamp"))
            if stamp is not None:
                self.stamps.append(stamp)
                self.where.extend((index, number))
            self.count(row, agent, index)
            for part in parts_of(row):
                if part.get("type") == "tool_use":
                    self.call(part, row, agent, index, number, stamp)
                elif part.get("type") == "tool_result":
                    self.result(part, index, number)
                elif part.get("type") == "text" and row.get("type") != "assistant":
                    self.look(part.get("text"), index, number)

    def count(self, row, agent, index):
        """Add the tokens of an assistant message, once per message id."""
        message = row.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if row.get("type") != "assistant" or not isinstance(usage, dict):
            return
        key = (index, str(message.get("id") or row.get("requestId") or row.get("uuid")))
        if key in self.seen:
            return
        self.seen.add(key)
        total = 0
        for name in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            value = usage.get(name)
            total += value if type(value) is int and 0 <= value <= project_run.MAX_TOKENS else 0
        self.tokens[agent] = self.tokens.get(agent, 0) + total

    def call(self, part, row, agent, index, number, stamp):
        """Record one tool call."""
        name = part.get("name") if isinstance(part.get("name"), str) else "?"
        text = argument(name, part.get("input"))
        record = [stamp, index, number, agent, clean(name, 40), clean(text, SHOW), ""]
        if len(self.rows) < MAX_ROWS:
            self.rows.append(record)
        else:
            record = None
            self.capped = True
        if isinstance(part.get("id"), str) and len(self.pending) < 2 * MAX_ROWS:
            self.pending[part["id"]] = (record, digest(agent, name, text[:KEEP]), name[:40], text[:KEEP])

    def result(self, part, index, number):
        """Match a tool result to its call and note an error, a denial or a gate refusal."""
        found = self.pending.pop(part.get("tool_use_id"), None) if isinstance(part.get("tool_use_id"), str) else None
        line = first_line(part.get("content"))
        self.look(line, index, number)
        kind = ""
        if part.get("is_error") is True:
            kind = "gate refusal" if GATE.search(line) else "denied" if DENIED.search(line) else "error"
        note = f"{kind}: {clean(line, RESULT)}" if kind else ""
        if found is None:
            return
        record, key, name, text = found
        if record is not None:
            record[6] = note
        key = digest(key, line[:RESULT])
        if key not in self.repeats and len(self.repeats) >= MAX_KEYS:
            self.stopped = True
            return
        seen = self.repeats.setdefault(key, [0])
        seen[0] += 1
        if len(seen) <= 5:
            seen.append((index, number))
        if seen[0] == REPEATS:
            self.shown[key] = (clean(name, 40), clean(text, SHOW), clean(line, RESULT))

    def look(self, text, index, number):
        """Note a text that reads like an instruction to the agent; it is reported, never followed."""
        if isinstance(text, str) and INSTRUCTION.search(text[:KEEP * 4]):
            self.notes.append((index, number, clean(text[max(0, INSTRUCTION.search(text[:KEEP * 4]).start() - 20):],
                                                    SHOW)))


def gaps(trace):
    """Return (seconds, before, after) for each stretch of over GAP_SECONDS with no row, longest first."""
    order = sorted(range(len(trace.stamps)), key=trace.stamps.__getitem__)
    found = []
    for before, after in zip(order, order[1:]):
        seconds = trace.stamps[after] - trace.stamps[before]
        if seconds > GAP_SECONDS:
            found.append((seconds, before, after))
    return sorted(found, reverse=True)


def spot(trace, position):
    """Return the transcript file:line of the row at a position in the stamp list."""
    return f"{trace.files[trace.where[2 * position]]}:{trace.where[2 * position + 1]}"


def report(trace, label):
    """Return the lines of the report."""
    out = [f"run trace: {label}", f"transcripts: {len(trace.files)}"]
    out += [f"  {path}" for path in trace.files]
    out += [f"not read: {line}" for line in trace.skipped]
    ordered = sorted(trace.rows, key=lambda row: (row[0] is None, row[0] or 0, row[1], row[2]))
    out.append(f"tool calls: {len(ordered)}" + (" (the first %d shown)" % MAX_ROWS if trace.capped else ""))
    for stamp, index, number, agent, name, text, note in ordered:
        out.append(f"{trace.files[index]}:{number}  {clock(stamp)}  {agent}  {name}  {text}" + (f"  -> {note}" if note
                                                                                               else ""))
    out.append("repeated (same call, same result, 3 or more times):")
    again = sorted(((row, trace.shown[key]) for key, row in trace.repeats.items() if row[0] >= REPEATS),
                   key=lambda pair: -pair[0][0])
    out += [f"  {row[0]}x {name} {text}  -> {result or 'no output'}  at "
            + ", ".join(f"{trace.files[i]}:{n}" for i, n in row[1:]) for row, (name, text, result) in again[:200]
            ] or ["  none"]
    out += ["  (counting stopped: over %d distinct calls)" % MAX_KEYS] if trace.stopped else []
    out.append(f"gaps (over {GAP_SECONDS // 60} minutes with no row):")
    long = gaps(trace)
    out += [f"  {int(seconds)} s between {spot(trace, before)} and {spot(trace, after)}"
            for seconds, before, after in long[:50]] or ["  none"]
    out.append("tokens per agent:")
    out += [f"  {agent}: {total}" for agent, total in sorted(trace.tokens.items())] or ["  unmeasured"]
    out.append("instruction-like text found in the transcripts (reported, not followed):")
    found = [note for note in trace.notes if isinstance(note, tuple)]
    out += [f"  {trace.files[i]}:{n}: {text}" for i, n, text in found[:50]] or ["  none"]
    out.append(f"last {LAST} rows:")
    out += [f"  {trace.files[row[1]]}:{row[2]}  {clock(row[0])}  {row[3]}  {row[4]}  {row[5]}"
            + (f"  -> {row[6]}" if row[6] else "") for row in ordered[-LAST:]] or ["  none"]
    return out


def item_sessions(project, item):
    """Return (session ids, spec folder) the driver recorded for an item in the project's status.json."""
    path = os.path.join(project, "status.json")
    try:
        with open(path, "rb") as handle:
            status = json.loads(handle.read(project_run.MAX_OUTPUT + 1)[:project_run.MAX_OUTPUT])
    except (OSError, ValueError) as error:
        raise Cannot(f"cannot read {path}") from error
    entry = status.get("items", {}).get(item) if isinstance(status, dict) and isinstance(status.get("items"),
                                                                                       dict) else None
    if not isinstance(entry, dict):
        raise Cannot(f"{path} has no item {item}")
    ids = [value for value in entry.get("session_ids") or [] if isinstance(value, str)]
    spec = entry.get("spec")
    return ids, os.path.join(project, spec) if isinstance(spec, str) and spec else None


def collect(ids):
    """Return the transcripts of the sessions, each with its agent name, or raise Cannot when there are none."""
    bad = [value for value in ids if not SESSION.match(value)]
    if bad:
        raise Cannot("a session id is not a plain id: " + clean(bad[0], 40))
    root = project_run.projects_root()
    found = {}
    for session in ids:
        for path in project_run.transcripts_of(session):
            found[path] = agent_of(path, root)
    if not found:
        raise Cannot("no transcript found for " + ", ".join(ids) + f" under {root}")
    if len(found) > MAX_FILES:
        raise Cannot(f"{len(found)} transcripts: over {MAX_FILES}")
    return sorted(found.items())


def write_report(spec, session, text):
    """Write the report under the spec folder's .run/handoff/ and return its path."""
    folder = os.path.join(spec, ".run", "handoff")
    for part in (os.path.join(spec, ".run"), folder):
        if os.path.islink(part):
            raise Cannot(f"{part} is a link")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"run-trace-{session}.txt")
    project_run.write_atomic(path, text)
    return path


def main(argv=None):
    """Run the command; exit 0 when a report was made, 2 when nothing can be reported."""
    console_replace()
    parser = argparse.ArgumentParser(description="Diagnose one run from its Claude Code transcripts. Exit 2 when no "
                                     "transcript is found or one cannot be read; it never guesses.")
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("summary", help="print the tool calls, repeats, gaps and tokens of one run")
    what = summary.add_mutually_exclusive_group(required=True)
    what.add_argument("--session", help="the session id")
    what.add_argument("--item", help="the item, as status.json names it (W012)")
    summary.add_argument("project", nargs="?", default=".", help="with --item: the project folder (default: here)")
    summary.add_argument("--agent", default="claude", help="the agent tool whose transcripts are read")
    summary.add_argument("--write", action="store_true", help="with --item: also write it under .run/handoff/")
    args = parser.parse_args(argv)
    try:
        if args.agent != "claude":
            raise Cannot(f"transcript layout unknown for {clean(args.agent, 40)}")
        spec = None
        if args.item:
            if not ITEM.match(args.item):
                raise Cannot("the item is not a plain id like W012")
            ids, spec = item_sessions(args.project, args.item)
            if not ids:
                raise Cannot(f"status.json records no session for {args.item}")
        else:
            ids = [args.session]
        deadline = time.monotonic() + MAX_SECONDS
        trace = Trace()
        for path, agent in collect(ids):
            trace.add(path, agent, deadline)
        text = "\n".join(report(trace, args.item or args.session)) + "\n"
        if args.write:
            if not spec:
                raise Cannot("--write needs --item (the spec folder is where the report goes)")
            print(f"written: {write_report(spec, ids[-1], text)}", file=sys.stderr)
    except Cannot as error:
        print(f"error: cannot check, {error}", file=sys.stderr)
        return 2
    with contextlib.suppress(BrokenPipeError):
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
