"""A yes of a reviewer or the verifier counts only as the plugin's own agent of that role gave it, sealed at its return.

The Agent hook keeps, in the loop's home, what was asked for (the plan and spec, the findings file, the head, the
verify.md as it stood) and what the agent of that call returned. The plan check, the save of a findings file, the
verify record and the close review read that, never only a file the session can write. A no needs no seal. A spec
folder the hook never saw (an app with no Agent hook) is judged as before.
"""
import hashlib
import os
import re

import agent_identity
import agent_seal
import run_log_background
import run_log_reply
from run_log_notice import blocks

KEY = "reviews"  # in the spec folder's sealed record; "hooked" there says the Agent hook saw this folder
PLAN, VERIFIER, CLOSE = "plan-reviewer-agent", "verifier-agent", "close-security-reviewer-agent"
READERS = ("reviewer-agent", "security-reviewer-agent", CLOSE)  # their answer is a findings reply
ROLES = (*READERS, PLAN, VERIFIER)
VERDICTS = re.compile(r"(?m)^[ \t]*#*[ \t]*Verdicts[ \t]*:?[ \t]*$")
ANSWERED = re.compile(r"^[ \t>*-]*evidence \d+\s*:")
START = re.compile(r"(?i)^(?:(?:the\s+)?verdict(?:\s+is)?\s*:?\s*)?ok\b")
COUNT = re.compile(r"(?i)\b(?:(\d+)\s+(?:new\s+|open\s+)?findings?|findings?(?:\s+count)?\s*[:=]\s*(\d+))\b")
UNLESS = re.compile(r"(?i)\b(?:once|if|unless|provided|not)\b")
AGAIN = "Start engineering-loop:{agent} again, in the foreground, with its RUN-LOG line, and save its reply unchanged."


def record_of(spec_dir):
    """Return the spec folder's sealed record, {} when none."""
    return agent_seal.held(spec_dir)


def required(spec_dir):
    """Say whether the Agent hook has seen this spec folder, so a yes must be one it sealed."""
    return bool(record_of(spec_dir).get("hooked"))


def file_sha(path):
    """Return a file's sha256, or None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def place(spec_dir, file):
    """Return a findings file as a path relative to the spec folder, however the call spelled it."""
    path = str(file)
    if not os.path.isabs(path):
        path = os.path.join(spec_dir, path) if path.replace("\\", "/").startswith(".run/") else os.path.abspath(path)
    return os.path.relpath(os.path.realpath(path), os.path.realpath(spec_dir)).replace(os.sep, "/")


def key_of(spec_dir, fields):
    """Return the name a call's seal is kept under, or None for a call that gives no yes of its own."""
    agent = fields.get("agent")
    if agent in (PLAN, VERIFIER):
        return agent
    return place(spec_dir, fields["findings"]) if agent in READERS and fields.get("findings") else None


def reviewed(spec_dir, agent):
    """Return what the asked agent is to judge, as it stands now."""
    if agent == PLAN:
        return {name: file_sha(os.path.join(spec_dir, f"{name}.md")) for name in ("plan", "spec")}
    return {"before": file_sha(os.path.join(spec_dir, "verify.md"))} if agent == VERIFIER else {}


def own(call, agent):
    """Say whether the call ran this plugin's agent of the role; a call that names no type did not."""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    kind = tool.get("subagent_type")
    return bool(kind) and agent_identity.ours(kind, agent, call.get("cwd"))


def rows_of_verify(text):
    """Return the row digests of a verify.md text."""
    from verify_record_table import row_digests
    return row_digests(text or "")


def read_verify(spec_dir):
    """Return verify.md's text, or ''."""
    try:
        with open(os.path.join(spec_dir, "verify.md"), encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def on_call(event, call, fields):
    """The Agent hook's part for one call with a RUN-LOG line; return the words to show, or ''."""
    spec_dir, agent = fields["spec"], fields.get("agent")
    key = key_of(spec_dir, fields) if agent in ROLES and own(call, agent) else None
    now = reviewed(spec_dir, agent) if key and event == "pre" else {}
    said = run_log_reply.reply_of(call) if key and event == "post" else ""
    background = event == "post" and run_log_background.launched_in_background(call)
    transcript = run_log_reply.transcript_of(call) if key and event == "post" else None

    def change(record):
        record["hooked"] = True
        if not key:
            return
        seals = record.setdefault(KEY, {})
        if event == "pre":  # a new asking: what the role answered before counts no longer
            for old in [name for name, one in seals.items()
                        if agent == CLOSE and one.get("head") and same_head(one["head"], fields.get("head") or "")]:
                del seals[old]
            seals[key] = {"agent": agent, "asked": now, "head": fields.get("head")}
            return
        entry = seals.setdefault(key, {"agent": agent, "asked": reviewed(spec_dir, agent) if agent != VERIFIER else {}})
        entry.update(text="" if background else said, transcript=transcript, background=background)
        if agent == VERIFIER and not background and file_sha(os.path.join(spec_dir, "verify.md")) not in (
                None, entry["asked"].get("before")):  # it wrote the table during this call
            entry["rows"] = rows_of_verify(read_verify(spec_dir))

    agent_seal.update(spec_dir, change)
    return "what it returned is sealed" if key and event == "post" and not background else ""


def answer(entry):
    """Return the agent's answer: the latest report its transcript holds (a resumed agent runs no hook), else the
    one the hook took."""
    if not entry:
        return ""
    later = ""
    if entry.get("transcript"):
        later = run_log_reply.handed_back(entry["transcript"]) or agent_seal.said_last(entry["transcript"])
    return later or entry.get("text") or ""


def findings_said(text):
    """Return (the reply read as save-findings reads it, its counts or None when it is not a findings reply)."""
    from collect_run_summary_findings import check_findings, tidy_findings
    reply = VERDICTS.split(text or "")[0]
    if not reply.strip():
        return "", None
    tidy = tidy_findings(reply.rstrip() + "\n")[0]
    return tidy, check_findings(tidy, "findings-reply.md")[0]


def decisive(text):
    """Return the rows of a findings text that say no: each blocking row, and each evidence answer."""
    from collect_run_summary_findings import blocking_lines, file_lines
    return [" ".join(line.split()) for line in [*blocking_lines(text),
                                                *(line for line in file_lines(text) if ANSWERED.match(line))]]


def seal_for(spec_dir, rel):
    """Return the seal of a findings file: its own, or that of the cut round it recovers."""
    from collect_run_summary_findings import recovery
    seals = record_of(spec_dir).get(KEY, {})
    if rel in seals:
        return seals[rel]
    for named, entry in seals.items():
        found = recovery(spec_dir, named) if named.endswith(".md") else None
        if found and found[1] == rel:
            return entry
    return None


def saved_refusal(spec_dir, agent, file, text):
    """Return why a findings text may not be saved or recorded as this reviewer's, or ''."""
    if agent is not None and agent not in READERS or not required(spec_dir):
        return ""
    entry = seal_for(spec_dir, place(spec_dir, file))
    if agent is None and not entry:  # which agent it is for, only its seal says here
        return ""
    agent = agent or entry["agent"]
    mine = decisive(text)
    reply, counts = findings_said(answer(entry)) if entry else ("", None)
    lost = [row for row in decisive(reply) if row not in mine]
    if lost:
        return (f"the agent's own answer has a row this file lacks or words otherwise: {lost[0][:120]!r}. "
                "Save its reply unchanged.")
    if mine or counts is not None and not agent_seal.refuses(reply):
        return ""
    return ("no yes of this agent is sealed for this file (it was not the plugin's own agent, or its answer is not "
            f"in the findings format). {AGAIN.format(agent=agent)}")


def unsaved_refusal(spec_dir, agent, file, text):
    """Return saved_refusal for a text about to be saved: the start in the run log says whose file it is."""
    if not required(spec_dir):
        return ""
    from collect_run_summary_log import load_or_empty
    rel = place(spec_dir, file)
    named = [event for event in load_or_empty(spec_dir)
             if event["kind"] == "start" and event.get("findings_file") == rel]
    agent = named[-1].get("agent") if named else agent
    return saved_refusal(spec_dir, agent, file, text)


def typed_refusal(spec_dir, agent, blocking):
    """Return why a reviewer's return may not be recorded as nothing blocking from typed counts, or ''."""
    if agent not in READERS or blocking != 0 or not required(spec_dir):
        return ""
    return "a review's yes is read from its findings file (--findings-file), not from typed counts"


def says_ok(text):
    """Say whether the plan reviewer's first line says ok, with no finding counted and no condition."""
    first = next((line for line in (text or "").splitlines() if line.strip()), "")
    first = re.sub(r"[*_`\"']", "", first).strip().lstrip("#->{ ").strip()
    if not START.match(first) or any(int(one or two) for one, two in COUNT.findall(first)):
        return False
    plain = re.sub(r"(?i)\b(?:no|0)\s+gaps?\b|\bnot?\s+blocking\b|\bnot?\s+findings?\b", " ", first)
    return not UNLESS.search(plain) and not re.search(r"(?i)\bgaps\b", plain)


def plan_refusal(spec_dir):
    """Return why a plan review with no finding does not count, or ''."""
    if not required(spec_dir):
        return ""
    entry = record_of(spec_dir).get(KEY, {}).get(PLAN)
    if not says_ok(answer(entry)):
        return "no 'ok' on the first line of its own answer is sealed"
    was, now = entry.get("asked", {}), reviewed(spec_dir, PLAN)
    changed = [f"{name}.md" for name in ("plan", "spec") if was.get(name) != now[name]]
    return f"{' and '.join(changed)} changed after it was asked" if changed else ""


def written_by(transcript, target):
    """Return the text an agent's Write and Edit calls left in the target file, or None when it wrote none."""
    text, wanted = None, os.path.normcase(os.path.realpath(target))
    for row in run_log_reply.rows(transcript) if transcript else ():
        for block in blocks(row):
            given = block.get("input") if block.get("type") == "tool_use" else None
            if not isinstance(given, dict) or not isinstance(given.get("file_path"), str):
                continue
            if os.path.normcase(os.path.realpath(given["file_path"])) != wanted:
                continue
            if block.get("name") == "Write" and isinstance(given.get("content"), str):
                text = given["content"]
            elif block.get("name") == "Edit" and text is not None:
                old, new = str(given.get("old_string") or ""), str(given.get("new_string") or "")
                if old:
                    text = text.replace(old, new) if given.get("replace_all") else text.replace(old, new, 1)
    return text


def verify_refusal(spec_dir):
    """Return why verify.md's table is not the verifier's own, or ''."""
    if not required(spec_dir):
        return ""
    entry = record_of(spec_dir).get(KEY, {}).get(VERIFIER) or {}
    wrote = written_by(entry.get("transcript"), os.path.join(spec_dir, "verify.md"))
    theirs = rows_of_verify(wrote) if wrote is not None else entry.get("rows")
    if theirs and theirs == rows_of_verify(read_verify(spec_dir)):
        return ""
    return ("the table of verify.md is not sealed as the verifier's own: it was not written by the plugin's "
            "verifier agent, or it changed since. Start engineering-loop:verifier-agent again, in the foreground, "
            "with its RUN-LOG line.")


def same_head(one, other):
    """Say whether two forms of a commit id name one commit."""
    short = min(len(one), len(other))
    return short >= 7 and one[:short] == other[:short]


def close_answer(spec_dir, head):
    """Return (the close reviewer's sealed reply for head, why it cannot be read or None)."""
    for entry in record_of(spec_dir).get(KEY, {}).values():
        if entry["agent"] == CLOSE and entry.get("head") and same_head(entry["head"], head):
            reply, counts = findings_said(answer(entry))
            if counts is not None and not agent_seal.refuses(reply):
                return reply, None
    return "", (f"no answer of the plugin's close security reviewer is sealed for head {head}; "
                f"{AGAIN.format(agent=CLOSE)}")
