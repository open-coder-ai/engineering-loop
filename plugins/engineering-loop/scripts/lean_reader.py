"""The lean run's one reader: when it is wanted, the one Agent call that starts it, and what its reply says.

`order` writes the diff, the facts and the prompt into the run folder and notes the call in the loop's home. The Agent
hook keeps what the agent of exactly that call returns (agent_seal) and writes it to reader-reply.md; `take` trusts
only what is sealed.
"""
import json
import os
import re

import agent_seal
import lean_reader_inputs as written
import lean_reader_reply as replies
import model_choice
import run_log_reply
from lean_reader_reply import NotRead
from loop_md import read_text, stop
from run_log_notice import blocks

FIRST, LOOK, AGENT = "reader", "reader-look", "reader-agent"
LIMITS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean.json")
SIGNALS = ("public", "data", "security")
OLD_TEST = "old-test"  # FACTS: an existing test was altered or removed, and a point is said to ask for it
MAX_FILES = 5  # when lean.json says no other: the small path's size
DOCS = re.compile(r"(?i)(^|/)(readme|changelog|contributing|license|notice)(\.[a-z]+)?$"
                  r"|^docs/.*\.(md|rst|txt|png|svg)$")
TESTS = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|(_test|\.test|\.spec)\.[A-Za-z0-9]+$")


def limits():
    """Return lean.json, or {} when it cannot be read."""
    try:
        with open(LIMITS, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def listed(points, name):
    """Return the Files or Touches entries of points, given as the text of points.md or as a mapping."""
    if isinstance(points, str):
        line = re.search(rf"(?mi)^{name}:(.*)$", points)
        value = line.group(1) if line else ""
    else:
        value = (points or {}).get(name, "")
    words = value.split(",") if isinstance(value, str) else value or []
    return [str(word).strip() for word in words if str(word).strip().lower() not in ("", "none")]


def setting(path, label):
    """Return the text of the settings file's `- label:` line, comments and backticks dropped, or ''."""
    if not path or not os.path.isfile(path):
        return ""
    found = re.search(rf"(?m)^-\s*{re.escape(label)}:[ \t]*(.*)$", read_text(path))
    return found.group(1).split("<!--")[0].strip().strip("`[]") if found else ""


def quiet(changed, altered):
    """Say whether every changed file is a document or a new test: nothing there an input can reach."""
    names = [one.get("file") if isinstance(one, dict) else one for one in altered]
    return all(DOCS.search(name) or (TESTS.search(name) and name not in names) for name in changed)


def wanted(points, facts, settings, flags):
    """Return why a reader is to read this change, or '' when nobody is."""
    changed = list((facts.get("files") or {}).get("changed") or [])
    if not changed:
        return ""
    if (flags or {}).get("care"):
        return "you asked for it (--care)"
    if setting(settings, "Independent check").lower().startswith("always"):
        return "the settings file says Independent check: always"
    if OLD_TEST in (facts.get("signals") or []):
        return "an existing test was changed to fit a point of the request"
    if quiet(changed, (facts.get("old_tests") or {}).get("changed") or []):
        return ""
    declared = [word.lower() for word in listed(points, "touches")]
    signals = [name for name in SIGNALS if name in declared or name in (facts.get("signals") or [])]
    if signals:
        return f"the change touches {', '.join(signals)}"
    most = limits().get("max_files", MAX_FILES)
    if not declared and len(listed(points, "files")) <= most < len(changed):
        return f"taken for a small task, but {len(changed)} files changed"
    return ""


def model(ctx):
    """Return the reader's model: the person's flag, the settings file's review group, then the middle one."""
    found = re.search(r"\breview\b\s*[:=]?\s*\[?([^\]\s·,]+)", setting(ctx.settings, "Models"))
    for name in ((ctx.flags or {}).get("model_review"), found and found.group(1)):
        chosen = model_choice.clean({"review": name or ""}).get("review")
        if chosen and model_choice.VALUE.fullmatch(chosen):
            return chosen
    import lean_builder  # here: the names of the models are its own (lean.json)
    middle = lean_builder.default_model("middle")
    if not middle:
        stop("could not check: no middle model is named and none is set for the review group")
    return middle


def open_blocks(rows):
    """Return the BLOCK rows of a list."""
    return [one for one in rows or [] if one.get("level") == "BLOCK"]


def order(ctx, why, rows=None):
    """Return the DO text that starts the reader. With its own BLOCK rows, given or in the record, it is the one look
    at the repair; `why` is for the caller's own line."""
    import lean_record  # here: the record is only needed to order, never to judge or read
    facts = lean_record.get(ctx.spec, "facts")
    if not facts:
        stop("could not check: no facts are recorded for the reader")
    rows = open_blocks(rows if rows is not None else (lean_record.get(ctx.spec, "reader") or {}).get("rows"))
    role = LOOK if rows else FIRST
    tests = written.changed_tests(facts) if OLD_TEST in (facts.get("signals") or []) else []
    path, files = written.inputs(ctx, facts, role, rows, tests)
    spec = ctx.spec.replace("\\", "/")
    spec = f'"{spec}"' if " " in spec else spec
    prompt = f"RUN-LOG: spec={spec} stage=verify agent={AGENT}\nRead {path} and do what it says."
    if role == FIRST:  # a new first reading: an earlier look is no longer the one to take
        agent_seal.update(ctx.spec, lambda record: [record.get(key, {}).pop(LOOK, None)
                                                    for key in ("asked", "returned")])
    kept = os.path.join(ctx.spec, ".run", agent_seal.REPLY)
    if os.path.lexists(kept):
        os.remove(kept)  # an earlier reading's: the hook writes this one's
    agent_seal.ask(ctx.spec, role, AGENT, prompt, path, files=files, rows=rows, tests=tests)
    return (f"DO: start engineering-loop:{AGENT}, model {model(ctx)}, in the foreground, with exactly this prompt:\n"
            f"{prompt}")


def reports(transcript):
    """Yield each thing an agent's transcript says it reported, oldest first."""
    for line in run_log_reply.rows(transcript):
        for block in blocks(line):
            given = block.get("input")
            if block.get("type") == "tool_use" and block.get("name") == "SubagentHandback" and isinstance(given, dict):
                yield str(given.get("message") or "")
            elif line.get("type") == "assistant" and block.get("type") == "text":
                yield str(block.get("text") or "")


def received(ctx, role):
    """Return what the hook kept of the reader's return, or None when it has kept nothing. Of a background reader,
    whose end no hook sees, the first whole report in its transcript: a later one could have been asked for."""
    entry = agent_seal.held(ctx.spec).get("returned", {}).get(role)
    if not entry:
        return None
    if not entry.get("background"):
        return entry.get("text") or ""
    for text in reports(entry.get("transcript")):
        try:
            replies.lines_of(text)
        except NotRead:
            continue
        return text
    return None


def strays(ctx, kept, reply):
    """Return words when a reply is offered or lies there that is not the reader's own: the hook writes one file."""
    plain = " ".join((kept or "").split())
    offered = [reply] if reply and reply.strip() else []
    try:
        names = os.listdir(ctx.run)
    except OSError:
        names = []
    foreign = any(name.startswith("reply-") and "reader" in name for name in names)
    path = os.path.join(ctx.run, agent_seal.REPLY)
    if os.path.lexists(path):
        try:
            offered.append(read_text(path))
        except (OSError, UnicodeError, SystemExit):
            foreign = True
    if foreign or any(" ".join(one.split()) != plain for one in offered):
        return "a reply the hook did not get from the reader was offered or written, and was not used"
    return ""


def take(ctx, reply=None):
    """Return {"read", "why", "rows"} from the sealed return of the reader, never from `reply` alone. A look's rows
    are the asked BLOCK rows still open; one that cannot be read leaves them all open."""
    asked = agent_seal.held(ctx.spec).get("asked", {})
    role = LOOK if LOOK in asked else FIRST
    one = asked.get(role)
    kept = received(ctx, role) if one else None
    stray = strays(ctx, kept, reply)
    before = one["rows"] if one and role == LOOK else []
    try:
        if not one:
            raise NotRead("no reader was asked for")
        if kept is None:
            raise NotRead("the hook has seen no whole reply from it")
        if role == LOOK:
            rows = replies.look(kept, ctx.repo, before)
        else:
            rows = replies.report(kept, ctx.repo, one.get("tests"))
    except NotRead as why:
        return {"read": False, "why": "; ".join(filter(None, [str(why), stray])), "rows": before}
    if stray and role == FIRST:
        rows.append(replies.note(stray))
    return {"read": True, "why": stray, "rows": rows}


def unread(why):
    """Return what the end says when no report could be read, also after the second ask."""
    return f"nobody but the author read this change, since {why}"
