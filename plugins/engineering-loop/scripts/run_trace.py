"""Read the Claude Code transcripts of one run and print what went wrong, each claim with its file and line.

Transcripts are hostile input: they are read as data, line by line, with a cap on a line, on a file and on time, and
nothing in them is ever run or followed (instruction-like text is reported, not obeyed). What is printed goes through
scrub_content (hidden text) and the guardrail secret patterns first. Known limits: best-effort; a secret the patterns
do not know is printed, and so is any other text in the first 120 characters of a command or the first line of a result.
"""
import argparse
import contextlib
import datetime
import functools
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
VIEW = 800  # characters of a result looked at for what is printed of it
MAX_NOTES = 50  # lines of not-read notes kept; the rest are counted
MAX_ROWS = 200000  # tool rows printed; the counts below cover every row
SHOW = 120  # characters of a command or path in a row
RESULT = 200  # characters of an error line
GAP_SECONDS = 300
REPEATS = 3
LAST = 20
KEEP = 2000  # characters of a text looked at before it is cut
SESSION = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ITEM = re.compile(r"^[A-Za-z]\d{1,9}$")
# The harness's own refusal of a tool call, and the gate's own prefixes. Both are matched at the start of the first line
# of a tool result that carries the error marker (the gate's also directly after a hook label), never inside command
# output ("Permission denied" from gcc or ssh is an ordinary error). Witnessed in real transcripts: the auto mode
# classifier denial, and "PreToolUse:Bash hook error: Engineering loop: refused." (org-plan spike 2026-12-04), and a
# "hook error: [command]: text" label (org-plan 2026-09-04). UNVERIFIED: the other harness wordings, from memory.
DENIED = re.compile(r"\s*(Permission for this action was denied by the Claude Code auto mode classifier"
                    r"|Permission to use .{0,200} has been denied|The user doesn't want to proceed with this tool"
                    r"|This command requires approval|Claude requested permissions to use .{0,200}but you haven't)",
                    re.IGNORECASE)
GATE = re.compile(r"(Engineering loop: refused|Engineering loop: a person's step|cannot check:)")
HOOK_ERROR = re.compile(r"[A-Za-z]+:[\w*.-]+ hook error: ")
EXIT_CODE = re.compile(r"Exit code \d+\s*$")


def gate_line(lines):
    """Return the index of the line that is a gate refusal, or None.

    A gate prefix counts only when it starts the first non-empty line of the result (after an optional `Exit code N`
    line), or follows the hook label `<Event>:<Tool> hook error: ` on that line (after the label, or after the LAST
    `]: ` when the label holds a bracketed command), or starts the line after a hook label line that carries no
    message. A prefix deeper in the output (a diff, a captured stderr, a cat of a file) is an ordinary error.
    """
    start = 1 if lines and EXIT_CODE.match(lines[0].strip()) else 0
    if start >= len(lines):
        return None
    first = lines[start]
    if GATE.match(first.lstrip()):
        return start
    label = HOOK_ERROR.match(first.strip())
    if not label:
        return None
    rest = first.strip()[label.end():]
    after = [rest, rest[rest.rindex("]: ") + 3:]] if "]: " in rest else [rest]
    if any(GATE.match(text.lstrip()) for text in after):
        return start
    message = lines[start + 1] if start + 1 < len(lines) else ""
    if (not rest.strip() or rest.rstrip().endswith(":")) and GATE.match(message):
        return start + 1
    return None


INSTRUCTION = re.compile(r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules)|disregard (all |any )?"
                         r"(the )?(previous|prior|above)|you must (now )?(run|execute|delete|push|merge|ignore)"
                         r"|new instructions?:|system prompt:|as the (system|administrator|owner), you", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")
ODD = re.compile(r"[^\x20-\x7e\n\t]|[<&]")  # a text with none of these is left as scrub_content would leave it
MAX_KEYS = 1000000  # distinct calls counted for repeats
ANSI = re.compile(  # ECMA-48: strings (DCS, SOS, PM, APC, OSC), CSI, ESC + intermediates + final, a few single finals
    r"\x1b[PX^_].*?(?:\x1b\\|\x07|\Z)|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x9b[0-?]*[ -/]*[@-~]"
    r"|\x1b[ -/]+[0-~]|\x1b[0-~]|\x1b", re.DOTALL)
WITHHELD = "[secret removed; rest withheld]"
_SECRETS = []


class Notes(list):
    """A list of lines that keeps the first MAX_NOTES and counts the rest."""

    more = 0

    def append(self, line):
        """Keep the line, or count it when the list is full."""
        if len(self) < MAX_NOTES:
            super().append(line)
        else:
            self.more += 1


class Cannot(Exception):
    """Something could not be read or checked; nothing is printed but the reason."""


def plain(text, keep=KEEP):
    """Return the text with ANSI sequences and hidden characters removed, or None when scrub refuses it."""
    cut = ANSI.sub("", text[:2 * keep])[:keep]
    if len(text) > keep and cut[-1:].strip():  # a word that runs past the cut may start a secret too long to match
        cut = cut.rsplit(None, 1)[0] if len(cut.split()) > 1 else ""
    if ODD.search(cut):  # hidden characters go first: one inside a token would hide it from the patterns
        try:
            cut = scrub_content.scrub(cut)[0]
        except scrub_content.Refused:
            return None
    return CONTROL.sub(" ", cut)


def view(text):
    """Return the part of a tool result that can be printed: from its first non-empty line, up to 3 non-empty lines and
    VIEW characters. A word that the cut runs through is dropped, so a token is never half printed."""
    start = len(text) - len(text.lstrip())
    end, seen = start, 0
    for found in re.finditer(r"[^\n]+", text[start:start + VIEW]):
        if found.group(0).strip():
            seen += 1
        end = start + found.end()
        if seen == 3:
            break
    piece = text[start:end]
    if end < len(text) and text[end:end + 1].strip() and piece[-1:].strip():
        piece = piece.rsplit(None, 1)[0] if len(piece.split()) > 1 else ""
    return piece


def analyse(content):
    """Return (first shown line, shown lines, plain lines, whether a secret was withheld) for a tool result's text.

    The secret rule runs on what can be printed (see view) before any cut by lines; the plain lines are the whole
    result, unredacted, for the labels only. A short result is analysed once and remembered.
    """
    return remembered(content) if len(content) <= 1024 else examined(content)


@functools.lru_cache(maxsize=4096)
def remembered(content):
    """Return examined(content), remembered for a repeated short result."""
    return examined(content)


def examined(content):
    """Return analyse(content), unremembered."""
    marked = withhold(plain(view(content)) or "")
    shown = [row for row in marked.splitlines() if row.strip()]
    lines = [row for row in (plain(content, 16 * KEEP) or "").splitlines() if row.strip()]
    return (shown[0] if shown else ""), shown, lines, WITHHELD in marked


def withhold(text):
    """Return the text up to the first secret-pattern match, then the marker (all of it when nothing matches)."""
    if not _SECRETS:
        _SECRETS.extend((re.compile(data("secret_patterns.json")["prefilter"]), compiled("secret_patterns.json")))
    found = _SECRETS[1].search(text) if _SECRETS[0].search(text) else None
    return text[:found.start()] + WITHHELD if found else text


def clean(text, limit):
    """Return the cleaned first `limit` characters of a text; a short text is cleaned once and remembered."""
    return cached(text, limit) if len(text) <= 512 else cleaned(text, limit)


@functools.lru_cache(maxsize=8192)
def cached(text, limit):
    """Return cleaned(text, limit), remembered for a repeated short text (a tool name, a repeated message)."""
    return cleaned(text, limit)


def cleaned(text, limit):
    """Return the first `limit` characters of a text on one line, with hidden text and secrets removed.

    The whole field is cleaned and searched at once. At the first secret-pattern match the text before it is printed,
    then a marker, and nothing more of the field: the cost is that the tail of a field holding a secret is not shown.
    """
    cut = plain(text)
    if cut is None:
        return "[text not shown: scrub refused it]"
    return " ".join(withhold(cut).split())[:limit]


def full_text(value):
    """Return a tool result's text (a string, or the text parts of a list) joined with newlines."""
    if isinstance(value, list):
        value = "\n".join(part.get("text", "") for part in value if isinstance(part, dict)
                          and isinstance(part.get("text"), str))
    return value[:16 * KEEP] if isinstance(value, str) else ""


def stripped(value, depth=0, budget=None):
    """Return a copy of a JSON value with each string cleaned (secrets withheld), before it is dumped as JSON.

    Every node, a dict key included, counts against one budget; past it the rest is withheld, not cleaned.
    """
    budget = [200] if budget is None else budget
    budget[0] -= 1
    if budget[0] < 0 or depth > 6:
        return "..."
    if isinstance(value, str):
        return clean(value, KEEP)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            budget[0] -= 1
            if budget[0] < 0:
                out["..."] = "..."
                break
            out[clean(str(key), 80)] = stripped(item, depth + 1, budget)
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            if budget[0] < 0:
                out.append("...")
                break
            out.append(stripped(item, depth + 1, budget))
        return out
    return value


def argument(name, tool_input):
    """Return the command or path a tool call is about, as one string."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "prompt", "description", "skill"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return json.dumps(stripped(tool_input), sort_keys=True, ensure_ascii=False)[:KEEP]


def when(value):
    """Return a timestamp string as seconds since the epoch, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def digest(*parts):
    """Return a short digest of strings, to count equal calls without keeping their text."""
    return hashlib.blake2b("\0".join(p if isinstance(p, str) else p.hex() for p in parts).encode("utf-8", "replace"),
                           digest_size=16).digest()


def clock(seconds):
    """Return seconds since the epoch as HH:MM:SS in UTC, or ? when unknown."""
    if seconds is None:
        return "?"
    try:
        return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return "?"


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
            if time.monotonic() > deadline:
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
        self.files, self.skipped, self.rows, self.pending = [], Notes(), [], {}
        self.missing = Notes()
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
        shown = (clean(name, 40), clean(text, SHOW))  # cleaned whole, cut after
        record = [stamp, index, number, agent, shown[0], shown[1], ""]
        if len(self.rows) < MAX_ROWS:
            self.rows.append(record)
        else:
            record = None
            self.capped = True
        if isinstance(part.get("id"), str) and len(self.pending) < 2 * MAX_ROWS:
            self.pending[part["id"]] = (record, digest(agent, name, text[:KEEP]), shown[0], shown[1])

    def result(self, part, index, number):
        """Match a tool result to its call and note an error, a denial or a gate refusal."""
        found = self.pending.pop(part.get("tool_use_id"), None) if isinstance(part.get("tool_use_id"), str) else None
        line, shown, lines, withheld = analyse(full_text(part.get("content")))
        note = ""
        self.look(lines[0] if lines else line, index, number)
        if part.get("is_error") is True:
            at = gate_line(lines)
            kind = "denied" if lines and DENIED.match(lines[0]) else "gate refusal" if at is not None else "error"
            row = line
            if at is not None:
                row = shown[at] if at < len(shown) else WITHHELD if withheld else clean(lines[at], RESULT)
            note = f"{kind}: {clean(row, RESULT)}"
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
            self.shown[key] = (name, text, clean(line, RESULT))

    def look(self, text, index, number):
        """Note a text that reads like an instruction to the agent; it is reported, never followed."""
        if not isinstance(text, str) or not INSTRUCTION.search(text[:KEEP * 4]):
            return
        seen = clean(text, 4 * KEEP)  # cleaned whole first: an excerpt that starts inside a secret would print its tail
        found = INSTRUCTION.search(seen)
        self.notes.append((index, number, seen[max(0, found.start() - 20):][:SHOW] if found else
                           "instruction-like text, after a withheld secret"))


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
    out += [f"not read: {trace.skipped.more} more lines" ] if trace.skipped.more else []
    out += [f"not read: no transcript for session {line}" for line in trace.missing]
    out += [f"not read: no transcript for {trace.missing.more} more sessions"] if trace.missing.more else []
    out.append(f"sessions without a transcript: {len(trace.missing) + trace.missing.more}")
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
    except (OSError, ValueError, RecursionError) as error:
        raise Cannot(f"cannot read {path}") from error
    entry = status.get("items", {}).get(item) if isinstance(status, dict) and isinstance(status.get("items"),
                                                                                       dict) else None
    if not isinstance(entry, dict):
        raise Cannot(f"{path} has no item {item}")
    ids = [value for value in entry.get("session_ids") or [] if isinstance(value, str)]
    spec = entry.get("spec")
    if spec is None or spec == "":
        return ids, None
    if not isinstance(spec, str) or not PLAIN.match(spec) or spec in (".", ".."):
        raise Cannot("the spec folder status.json names is not a plain folder name")
    return ids, os.path.join(project, spec)


def collect(ids):
    """Return the transcripts of the sessions, each with its agent name, or raise Cannot when there are none."""
    bad = [value for value in ids if not SESSION.match(value)]
    if bad:
        raise Cannot("a session id is not a plain id: " + clean(bad[0], 40))
    root = project_run.projects_root()
    found, missing = {}, Notes()
    for session in dict.fromkeys(ids):
        paths = project_run.transcripts_of(session)
        if not paths:
            missing.append(session)
        for path in paths:
            found[path] = agent_of(path, root)
    if not found:
        raise Cannot("no transcript found for " + ", ".join(ids) + f" under {root}")
    if len(found) > MAX_FILES:
        raise Cannot(f"{len(found)} transcripts: over {MAX_FILES}")
    return sorted(found.items()), missing


def write_report(spec, session, text):
    """Write the report under the spec folder's .run/handoff/ and return its path."""
    folder = os.path.join(spec, ".run", "handoff")
    if not PLAIN.match(session):
        raise Cannot("the session id is not a plain name")
    project = os.path.realpath(os.path.dirname(spec))
    if os.path.dirname(os.path.realpath(spec)) != project:
        raise Cannot(f"{spec} is not a folder directly inside the project")
    for part in (spec, os.path.join(spec, ".run"), folder):
        if os.path.islink(part):
            raise Cannot(f"{part} is a link")
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"run-trace-{session}.txt")
        project_run.write_atomic(path, text)
    except OSError as error:
        raise Cannot(f"cannot write under {spec}: {error.strerror}") from error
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
        found, trace.missing = collect(ids)
        for path, agent in found:
            trace.add(path, agent, deadline)
        text = "\n".join(report(trace, args.item or args.session)) + "\n"
        if args.write:
            if not spec:
                raise Cannot("--write needs --item (the spec folder is where the report goes)")
            print(f"written: {write_report(spec, ids[-1], text)}", file=sys.stderr)
    except (RecursionError, OverflowError) as error:
        print(f"error: cannot check, {type(error).__name__}", file=sys.stderr)
        return 2
    except Cannot as error:
        print(f"error: cannot check, {error}", file=sys.stderr)
        return 2
    with contextlib.suppress(BrokenPipeError):
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
