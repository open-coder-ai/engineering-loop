"""The trace of one run: what its transcripts hold, collected in one pass, and the report of it."""
import gate_has_project
import os
from array import array

from run_trace_labels import DENIED, INSTRUCTION, gate_line
from run_trace_read import Notes, clock, digest, parts_of, rows_of, when
from run_trace_text import KEEP, WITHHELD, analyse, argument, clean, full_text

on_run = gate_has_project.Part("project_run")

MAX_ROWS = 200000  # tool rows printed; the counts below cover every row
SHOW = 120  # characters of a command or path in a row
RESULT = 200  # characters of an error line
GAP_SECONDS = 300
REPEATS = 3
LAST = 20
MAX_KEYS = 1000000  # distinct calls counted for repeats


def homed(path):
    """Return a transcript path with the person's home folder written as ~, so a report holds no home path."""
    home = os.path.expanduser("~")
    path = str(path)
    return "~" + path[len(home):] if home not in ("~", "", os.sep) and path.startswith(home + os.sep) else path


class Trace:
    """What one run's transcripts hold, collected in one pass."""

    def __init__(self):
        self.files, self.skipped, self.rows, self.pending = [], Notes(), [], {}
        self.missing = Notes()
        self.stamps, self.where = array("d"), array("I")
        self.repeats, self.tokens, self.seen, self.notes = {}, {}, set(), []
        self.shown, self.capped, self.stopped, self.total = {}, False, False, 0

    def add(self, path, agent, deadline, rows=None):
        """Read one transcript into the trace; `rows` are the (line, row) pairs of another agent's reader."""
        index = len(self.files)
        self.files.append(path)
        for number, row in rows_of(path, deadline, self.skipped) if rows is None else rows:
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
        ident = message.get("id") or row.get("requestId") or row.get("uuid")
        if ident:  # a row with no id is its own message: never merged with another id-less row
            key = (index, str(ident))
            if key in self.seen:
                return
            self.seen.add(key)
        total = 0
        for name in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            value = usage.get(name)
            total += value if type(value) is int and 0 <= value <= on_run.MAX_TOKENS else 0
        self.tokens[agent] = self.tokens.get(agent, 0) + total

    def call(self, part, row, agent, index, number, stamp):
        """Record one tool call."""
        name = part.get("name") if isinstance(part.get("name"), str) else "?"
        text = argument(name, part.get("input"))
        shown = (clean(name, 40), clean(text, SHOW))  # cleaned whole, cut after
        record = [stamp, index, number, agent, shown[0], shown[1], ""]
        self.total += 1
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
        if getattr(part, "unknown", False):  # only a reader's own Result carries this, never a row read from a file
            note = "exit unknown"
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
    return f"{homed(trace.files[trace.where[2 * position]])}:{trace.where[2 * position + 1]}"


def report(trace, label):
    """Return the lines of the report."""
    out = [f"run trace: {label}", f"transcripts: {len(trace.files)}"]
    out += [f"  {homed(path)}" for path in trace.files]
    out += [f"not read: {line}" for line in trace.skipped]
    out += [f"not read: {trace.skipped.more} more lines" ] if trace.skipped.more else []
    out += [f"not read: no transcript for session {line}" for line in trace.missing]
    out += [f"not read: no transcript for {trace.missing.more} more sessions"] if trace.missing.more else []
    out.append(f"sessions without a transcript: {len(trace.missing) + trace.missing.more}")
    ordered = sorted(trace.rows, key=lambda row: (row[0] is None, row[0] or 0, row[1], row[2]))
    out.append(f"tool calls: {trace.total}" + (" (the first %d shown)" % MAX_ROWS if trace.capped else ""))
    for stamp, index, number, agent, name, text, note in ordered:
        place = f"{homed(trace.files[index])}:{number}"
        out.append(f"{place}  {clock(stamp)}  {agent}  {name}  {text}" + (f"  -> {note}" if note else ""))
    out.append("repeated (same call, same result, 3 or more times):")
    again = sorted(((row, trace.shown[key]) for key, row in trace.repeats.items() if row[0] >= REPEATS),
                   key=lambda pair: -pair[0][0])
    out += [f"  {row[0]}x {name} {text}  -> {result or 'no output'}  at "
            + ", ".join(f"{homed(trace.files[i])}:{n}" for i, n in row[1:]) for row, (name, text, result) in again[:200]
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
    out += [f"  {homed(trace.files[i])}:{n}: {text}" for i, n, text in found[:50]] or ["  none"]
    out.append(f"last {LAST} rows:")
    out += [f"  {homed(trace.files[row[1]])}:{row[2]}  {clock(row[0])}  {row[3]}  {row[4]}  {row[5]}"
            + (f"  -> {row[6]}" if row[6] else "") for row in ordered[-LAST:]] or ["  none"]
    return out
