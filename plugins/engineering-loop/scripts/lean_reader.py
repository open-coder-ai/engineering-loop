"""The lean run's one reader: when it is wanted, the one Agent call that starts it, and what its reply says.

`order` writes the request, diff, facts and prompt into the run folder and notes the call in the loop's home. The Agent
hook keeps what the agent of exactly that call returns in the loop's home (agent_seal); `take` reads only that, never
a file.
"""
import os
import re

import agent_seal
import lean_client
import lean_facts_new_name as new_name
import lean_place
import lean_reader_inputs as written
import lean_reader_reply as replies
import model_choice
import run_log_reply
from lean_reader_reply import NotRead
from loop_md import read_text, stop
from run_log_notice import blocks

FIRST, LOOK, AGENT = "reader", "reader-look", "reader-agent"
SIGNALS = ("public", "data", "security")
OLD_TEST = "old-test"  # FACTS: an existing test was altered or removed, and a point is said to ask for it
AFTER = "the code changed after the look"
USUAL = ("the change holds more than a readme or the like, docs/ pages and new tests", AFTER)  # no reason of its own
DOCS = re.compile(r"(?i)(^|/)(readme|changelog|contributing|license|notice)(\.[a-z]+)?$"
                  r"|^docs/.*\.(md|rst|txt|png|svg)$")
TESTS = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|(_test|\.test|\.spec)\.[A-Za-z0-9]+$")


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


def quiet(changed, altered, tests=()):
    """Say whether every changed file is a document or a new test: nothing there an input can reach. `tests`: the
    changed files the check ran as tests though their names do not say so."""
    names = [one.get("file") if isinstance(one, dict) else one for one in altered]
    return all(DOCS.search(name) or ((TESTS.search(name) or name in tests) and name not in names) for name in changed)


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
    if weakly := new_name.why(facts):
        return weakly
    if facts.get("new_packages"):  # named by the request or not: a stranger's code all the same
        return "the change adds a new package"
    if quiet(changed, (facts.get("old_tests") or {}).get("changed") or [], facts["files"].get("tests") or ()):
        return ""
    declared = [word.lower() for word in listed(points, "touches")]
    signals = [name for name in SIGNALS if name in declared or name in (facts.get("signals") or [])]
    if signals:
        return " and ".join(lean_client.TOUCHES.get(one, f"it touches {one}") for one in signals)
    return USUAL[0]


def model(ctx):
    """Return the reader's model: the person's flag, the settings file's review group, then the middle one; "" for a
    client whose sessions keep their own."""
    found = re.search(r"\breview\b\s*[:=]?\s*\[?([^\]\s·,]+)", setting(ctx.settings, "Models"))
    for name in ((ctx.flags or {}).get("model_review"), found and found.group(1)):
        chosen = model_choice.clean({"review": name or ""}).get("review")
        if chosen and model_choice.VALUE.fullmatch(chosen):
            return chosen
    import lean_builder
    return lean_builder.default_model("middle")


def open_blocks(rows):
    """Return the BLOCK rows of a list."""
    return [one for one in rows or [] if one.get("level") == "BLOCK"]


def order(ctx, why, rows=None):
    """Return the DO text that starts the reader. With its own open BLOCK rows it is the one look at the repair;
    `why` is for the caller's own line."""
    import lean_record  # here: the record is only needed to order, never to judge or read
    facts = lean_record.get(ctx.spec, "facts")
    if not facts:
        stop("could not check: no facts are recorded for the reader")
    rows = open_blocks(rows)
    role = LOOK if rows else FIRST
    tests = written.changed_tests(facts) if OLD_TEST in (facts.get("signals") or []) else []
    path, files, blind = written.inputs(ctx, facts, role, rows, tests)
    spec = lean_place.folder(ctx.spec)
    spec = f'"{spec}"' if " " in spec else spec
    prompt = f"RUN-LOG: spec={spec} stage=verify agent={AGENT}\nRead {path} and do what it says."
    if role == FIRST:  # a new first reading: an earlier look is no longer the one to take
        agent_seal.update(ctx.spec, lambda record: [record.get(key, {}).pop(LOOK, None)
                                                    for key in ("asked", "returned")])
    named = model(ctx)
    agent_seal.ask(ctx.spec, role, AGENT, prompt, path, files=files, rows=rows, tests=tests, blind=blind, model=named)
    return f"DO: start {lean_client.start(AGENT, named)}, with exactly this prompt:\n{prompt}"


def reports(transcript):
    """Yield each thing an agent's transcript says it reported, oldest first."""
    for line in run_log_reply.rows(transcript):
        for block in blocks(line):
            given = block.get("input")
            if block.get("type") == "tool_use" and block.get("name") == "SubagentHandback" and isinstance(given, dict):
                yield str(given.get("message") or "")
            elif line.get("type") == "assistant" and block.get("type") == "text":
                yield str(block.get("text") or "")


def returned(ctx, role):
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


def current(ctx):
    """Return (the role last ordered, what was asked of it or None)."""
    asked = agent_seal.held(ctx.spec).get("asked", {})
    role = LOOK if LOOK in asked else FIRST
    return role, asked.get(role)


def messaged(entry):
    """Say whether the session sent any message after it started a background reader: whom it went to is not asked,
    since an agent is also reached by a name. A transcript that does not show the launch cannot clear it."""
    if not entry.get("background"):
        return False
    after = False
    for line in run_log_reply.rows(entry.get("session")):
        for block in blocks(line):
            if block.get("type") != "tool_use":
                continue
            after = after or block.get("id") == entry.get("launch")
            if after and block.get("name") == "SendMessage":
                return True
    return not after


def received(ctx):
    """Say whether the hook has kept a return of the reader last ordered; a background one only once it is whole."""
    role, one = current(ctx)
    return bool(one) and returned(ctx, role) is not None


def unseen(ctx):
    """Return why no reply of the reader last ordered counts: none came, or one that was not to its order."""
    why = agent_seal.held(ctx.spec).get("uncounted", {}).get(current(ctx)[0])
    return f"the reader's reply does not count: {why}" if why else "no reply of the reader was seen"


def note(ctx):
    """Return the line above an order that is said once more."""
    why = unseen(ctx)
    return "No reply was seen.\n" if why.startswith("no reply") else f"{why[0].upper()}{why[1:]}.\n"


def strays(ctx):
    """Return words when a reply file for the reader lies in the run folder: nothing of the program writes one."""
    try:
        names = os.listdir(ctx.run)
    except OSError:
        return ""
    if any(name.startswith(("reply-", "reader-reply")) and "reader" in name for name in names):
        return "a reply file lies in the run folder; the hook writes none, and it was not read"
    return ""


def take(ctx):
    """Return {"read", "why", "rows"} from the sealed return of the reader. A look's rows are the asked BLOCK rows
    still open, anything else it says a NOTE; one that cannot be read leaves them all open."""
    role, one = current(ctx)
    kept = returned(ctx, role) if one else None
    stray = strays(ctx)
    before = one["rows"] if one and role == LOOK else []
    try:
        if not one:
            raise NotRead("no reader was asked for")
        if kept is None:
            raise NotRead(unseen(ctx))
        if messaged(agent_seal.held(ctx.spec)["returned"][role]):
            raise NotRead("a message was sent after it was started")
        if role == LOOK:
            rows = replies.look(kept, ctx.repo, before)
        else:
            rows = replies.report(kept, ctx.repo, one.get("tests"))
            if not rows and one.get("blind"):  # "nothing found" in a change it never saw is no reading
                raise NotRead("it was shown none of the change: every changed file is too big, or nothing differs")
    except NotRead as why:
        return {"read": False, "why": "; ".join(filter(None, [str(why), stray])), "rows": before}
    if stray:
        rows.append(replies.note(stray))
    return {"read": True, "why": stray, "rows": rows}


def unread(why):
    """Return what the end says when no report could be read, also after the second ask."""
    return f"nobody but the author read this change, since {why}"
