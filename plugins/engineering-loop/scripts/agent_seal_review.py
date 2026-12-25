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
START = re.compile(r"(?i)^(?:(?:the\s+)?verdict(?:\s+is)?\s*:?\s*)?ok\b")
COUNT = re.compile(r"(?i)\b(?:(\d+)\s+(?:new\s+|open\s+)?findings?|findings?(?:\s+count)?\s*[:=]\s*(\d+))\b")
UNLESS = re.compile(r"(?i)\b(?:once|if|unless|provided)\b")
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
    from collect_run_summary_findings import from_spec  # here: the hook imports this module without the run log's
    path = os.path.abspath(from_spec(spec_dir, str(file)))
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


def says_ok(text):
    """Say whether the plan reviewer's first line says ok, with no finding counted and no condition."""
    first = next((line for line in (text or "").splitlines() if line.strip()), "")
    first = re.sub(r"[*_`\"']", "", first).strip().lstrip("#->{ ").strip()
    if not START.match(first) or any(int(one or two) for one, two in COUNT.findall(first)):
        return False
    return not UNLESS.search(first)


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


def plan_findings(spec_dir, not_reviewed):
    """Return the plan check's finding for a clean review that is not the reviewer's own, as a list."""
    why = plan_refusal(spec_dir)
    return [f"{not_reviewed} ({why}); start the plan reviewer again"] if why else []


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


def verifier_at_work(spec_dir):
    """Say whether the plugin's verifier was asked, has not returned, and its start is open in the run log."""
    entry = record_of(spec_dir).get(KEY, {}).get(VERIFIER)
    if not required(spec_dir) or entry is None or "text" in entry:  # the hook writes "text" at the return
        return False
    from collect_run_summary_log import load_or_empty
    from collect_run_summary_record import open_runs
    return bool(open_runs(load_or_empty(spec_dir)).get(("verify", VERIFIER)))


def same_head(one, other):
    """Say whether two forms of a commit id name one commit."""
    short = min(len(one), len(other))
    return short >= 7 and one[:short] == other[:short]
