"""What an agent the loop asked for returned, sealed by the Agent hook in the loop's home.

A script records what it asked (the role, the exact prompt, the inputs file as written); the hook keeps what the agent
of exactly that call returned. Nothing here takes a report from a command line or a file an agent writes. The record
is in the loop's home, where the gate refuses every session a write, beside the verify seal.
"""
import hashlib
import json
import os
import re
import uuid

import agent_identity
import close_witness
import gate_records
import loop_paths
import person_step
import run_log_background
import run_log_reply
from loop_md import write_atomic
from run_log_notice import blocks
from verify_record_base import text_sha256

KEY = "agent_seals"  # a key of the record in the loop's home
CORRECTION, CRITIC = "correction", "critic"
FIRST_ONLY = ("reader", "reader-look")  # the lean reader: the first return of the asked call counts, never a later one
REPLY = "reader-reply.md"  # where the lean reader's return is written for the run, in .run
VERDICT = re.compile(r"(?mi)^[ \t>*_#-]*(?:verdict:[ \t]*)?(APPROVE|REFUSE)[*_]*(?=[ \t]*(?:$|[.:,;(—-]))")
APPROVED = re.compile(r"(?i)approve(?:\s*[.:\-—–].*)?")
CONDITION = re.compile(r"(?i)\b(?:once|if|when|after|provided|unless|only|but)\b")


def digest(prompt):
    """Return the hash of an Agent prompt with its white space made plain."""
    return hashlib.sha256(" ".join(str(prompt).split()).encode()).hexdigest()


def held(spec_dir):
    """Return the spec folder's record, or {}."""
    return close_witness.held().get(KEY, {}).get(os.path.realpath(spec_dir), {})


def update(spec_dir, change):
    """Change the spec folder's record under the record's lock; change(record) edits it in place."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        whole = close_witness.held()
        change(whole.setdefault(KEY, {}).setdefault(os.path.realpath(spec_dir), {}))
        person_step.write_file(close_witness.path(), whole, gate_records.ACCEPT_RECORD)


def ask(spec_dir, role, agent, prompt, inputs, **more):
    """Record that this Agent call was asked for; an earlier return of the role counts no longer."""
    with open(inputs, "rb"):  # the inputs file is there
        asked = {"agent": agent, "prompt": digest(prompt), "inputs": inputs,
                 "inputs_sha256": text_sha256(inputs), **more}

    def change(record):
        record.setdefault("asked", {})[role] = asked
        record.get("returned", {}).pop(role, None)

    update(spec_dir, change)


def theirs(asked, tool, folder):
    """Say whether an Agent call is the one asked for, by the plugin's own agent, with its inputs file as written."""
    return (asked["prompt"] == digest(tool.get("prompt"))
            and agent_identity.ours(tool.get("subagent_type"), asked["agent"], folder)
            and os.path.isfile(asked["inputs"]) and text_sha256(asked["inputs"]) == asked["inputs_sha256"]
            and all(text_sha256(path) == was for path, was in asked.get("files", {}).items()))


def verdict(text):
    """Return APPROVE only when the first line says it, with no condition, and no later line is a REFUSE verdict."""
    first = next((line for line in (text or "").splitlines() if line.strip()), "")
    first = re.sub(r"^verdict\s*:\s*", "", re.sub(r"[*_`]", "", first).strip().lstrip("# -"), flags=re.I)
    said = APPROVED.fullmatch(first.strip())
    if not said or CONDITION.search(first) or "REFUSE" in {word.upper() for word in VERDICT.findall(text)}:
        return None
    return "APPROVE"


def refuses(text):
    """Say whether a return refuses: its first line starts with the word, or a verdict line anywhere says it."""
    first = next((line for line in (text or "").splitlines() if line.strip()), "")
    first = re.sub(r"^verdict\s*:\s*", "", re.sub(r"[*_`]", "", first).strip().lstrip("# -"), flags=re.I)
    lines = {word.upper() for word in VERDICT.findall(text or "")}
    return bool(re.match(r"(?i)refused?\b", first)) or "REFUSE" in lines


def judge_correction(record, asked, text, run):
    """Note a returned correction: an approval, a refusal that stays, or an unclear answer (`run` names it)."""
    changes = [[name, was, new] for name, (was, new) in sorted(asked.get("changes", {}).items())]
    if verdict(text) == "APPROVE":
        record.setdefault("approved", []).extend(seen(asked))
    elif refuses(text):
        record.setdefault("refused", []).extend(row for row in changes if row not in record.get("refused", []))
    else:
        held_runs = record.setdefault("unclear", [])
        held_runs.extend([*row, run] for row in changes if [*row, run] not in held_runs)


def barred(spec_dir, changes):
    """Return the files of {name: (from, to)} whose change no agent may be asked about again: one was refused, or two
    answers to it were neither APPROVE nor REFUSE. A file changed again is another change."""
    record = held(spec_dir)
    refused = {tuple(row) for row in record.get("refused", [])}
    unclear = [tuple(row[:3]) for row in record.get("unclear", [])]
    return [name for name, (was, new) in sorted(changes.items())
            if (name, was, new) in refused or unclear.count((name, was, new)) >= 2]


def keep(spec_dir, role, text, transcript, background=False):
    """Seal one return: its text, and the agent's transcript where a later report of the same agent is read."""
    latest = run_log_reply.handed_back(transcript) or said_last(transcript) or text
    entry = {"text": text, "transcript": transcript, "taken": run_log_reply.digest(latest),
             "background": background, "unreadable": not (text or transcript or background)}

    if role == CRITIC:
        import check_coverage_quick
        entry["about"] = check_coverage_quick.hashes(spec_dir)
    rows = [[role, row] for row in findings_of(role, text)]

    wrote = []

    def change(record):
        if role in FIRST_ONLY and record.get("returned", {}).get(role):
            return  # the same call started again: what the first one said stands
        wrote.append(text if role in FIRST_ONLY else "")
        record.setdefault("returned", {})[role] = entry
        named = record.setdefault("named", [])
        named.extend(row for row in rows if row not in named)
        asked = record.get("asked", {}).get(role, {})
        if role == CORRECTION and not background:  # a launch says nothing yet
            judge_correction(record, asked, text, f"{transcript}:{entry['taken']}" if transcript else uuid.uuid4().hex)

    update(spec_dir, change)
    if wrote and wrote[0]:
        write_reply(spec_dir, wrote[0])


def write_reply(spec_dir, text):
    """Write the lean reader's return beside the run; the sealed one stays what counts."""
    path = os.path.join(spec_dir, ".run", REPLY)
    if os.path.islink(path):
        os.remove(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text.encode("utf-8", "replace").decode("utf-8") + "\n")


def findings_of(role, text):
    """Return the findings a report holds, to be named in the pull request however they end: the critic's all, a
    reviewer's blocking rows."""
    if not text or role == CORRECTION or role in FIRST_ONLY:
        return []
    if role != CRITIC:
        from collect_run_summary_findings import blocking_lines, tidy_findings
        return blocking_lines(tidy_findings(text)[0])
    import check_coverage_quick
    try:
        return check_coverage_quick.parse(json.loads(critic_json(text)))[1]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return []


def critic_json(text):
    """Return the JSON object inside a critic's report, or ''."""
    found = re.search(r"\{.*\}", text or "", re.DOTALL)
    return found.group(0) if found else ""


def seen(asked):
    """Return the approvals of an asked correction: the files that still are what the reviewer was shown."""
    now = hashes(asked["repo"], sorted(asked["changes"]), asked["raw"])
    return [{"agent": asked["agent"], "file": name, "from": was, "to": new}
            for name, (was, new) in asked["changes"].items() if now.get(name) == new]


def hashes(repo, names, raw):
    """Return {name: the hash a lock would hold for it now}."""
    from check_tests_locked_git import digests
    return digests(repo, names, raw)


def said_last(transcript):
    """Return the last text of a sub-agent's transcript, or ''."""
    found = ""
    for row in run_log_reply.rows(transcript) if transcript else ():
        if row.get("type") == "assistant":
            found = "\n".join(str(block.get("text")) for block in blocks(row) if block.get("type") == "text") or found
    return found.strip()


def on_call(event, call, spec_dir):
    """The Agent hook's part: seal the return of a call that was asked for; return the words to show, or ''."""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    if event != "post":
        return ""
    asked = held(spec_dir).get("asked", {})
    role = next((name for name, one in asked.items() if theirs(one, tool, call.get("cwd"))), None)
    if role is None:
        return ""
    transcript = run_log_reply.transcript_of(call)
    if run_log_background.launched_in_background(call):
        keep(spec_dir, role, "", transcript, background=True)
        return ""
    keep(spec_dir, role, run_log_reply.reply_of(call), transcript)
    return "what it returned is sealed"


def late(fields, text, transcript):
    """A background agent that was asked for has ended: seal its report (quick_late, in the gate's hook)."""
    import quick_late
    spec_dir = fields["spec"]
    record = held(spec_dir)
    for role, asked in record.get("asked", {}).items():
        entry = record.get("returned", {}).get(role, {})
        if entry.get("background") and asked.get("reply", f"reply-{asked['agent']}.md") == quick_late.name_of(fields):
            keep(spec_dir, role, text, transcript)


def latest(spec_dir, role):
    """Return the role's sealed return, with the report its agent gave since (a resumed agent runs no Agent hook),
    or None. A background agent counts only once it has handed back."""
    entry = held(spec_dir).get("returned", {}).get(role)
    if not entry or not entry.get("transcript"):
        return entry
    text = run_log_reply.handed_back(entry["transcript"])
    if not text and not entry.get("background"):
        text = said_last(entry["transcript"])
    if not text or run_log_reply.digest(text) == entry.get("taken"):
        return entry
    keep(spec_dir, role, text, entry["transcript"])
    return held(spec_dir)["returned"][role]


def unapproved(spec_dir, by, changes):
    """Return the files of {name: (from, to)} no APPROVE of this agent was sealed for."""
    entry = held(spec_dir).get("returned", {}).get(CORRECTION, {})
    if entry.get("background"):
        latest(spec_dir, CORRECTION)
    have = {(one["agent"], one["file"], one["from"], one["to"]) for one in held(spec_dir).get("approved", [])}
    agent, stays = plain(by), set(barred(spec_dir, changes))  # a refusal outlasts any later yes
    return [name for name, (was, new) in sorted(changes.items()) if name in stays
            or not any((plain(who), name, was, new) == (agent, file, start, end) for who, file, start, end in have)]


def not_approved(spec_dir):
    """Return words for a correction whose agent returned, but not an approval; else ''."""
    entry = held(spec_dir).get("returned", {}).get(CORRECTION, {})
    if not entry.get("text") or verdict(entry["text"]):
        return ""
    asked = held(spec_dir).get("asked", {}).get(CORRECTION, {})
    again = "refused already, change the test or ask a person" if barred(spec_dir, asked.get("changes", {})) \
        else "ask it once more"
    return f" The agent returned, but its first line was not APPROVE: {again}."


def plain(name):
    """Return an agent's name without its plugin prefix, case or separators, as approver() compares it."""
    return re.sub(r"[^a-z]", "", name.split(":")[-1].lower())
