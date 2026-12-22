"""A quick run's sub-agent that the client moved to the background: what its end still does, heard on `SubagentStop`.

The Agent hook's `post` sees only the move, with the agent's id; that id is kept in the loop's home. Its stop then
seals the verifier's table, or saves a read-only agent's report, once, and only for the latest agent of its kind.
"""
import os

import loop_paths
import quick_record
import quick_seal
import run_log_background as back
import run_log_reply
from run_log_notice import blocks

KEY = "quick_late"
VERIFIER = "verifier-agent"


def slot(agent):
    """Return the name a background agent is kept under in the loop's home."""
    return os.path.join(loop_paths.home(), "late", agent)


def latest(spec_dir):
    """Return {reply file: [agent id, said]} of the read-only agents now in the background."""
    return quick_record.entry(spec_dir, KEY) or {}


def name_of(fields):
    """Return the name of the reply file of a call's RUN-LOG fields."""
    return "reply-" + (os.path.basename(fields["findings"]) if fields.get("findings") else f"{fields['agent']}.md")


def forget(spec_dir, name):
    """A new call of this kind: an earlier agent's late report is not its report."""
    held = latest(spec_dir)
    if held.pop(name, None) is not None:
        quick_record.save(spec_dir, KEY, held)


def running(spec_dir, name):
    """Say once that the agent behind a reply file is still in the background; a second ask is not held back."""
    held = latest(spec_dir)
    if name not in held or held[name][1]:
        return False
    quick_record.save(spec_dir, KEY, {**held, name: [held[name][0], True]})
    return True


def awaited(call, spec_dir, agent):
    """Say whether the call is the verifier the last `verify` printed, and if so wait for that agent's stop."""
    record = quick_seal.held(spec_dir)
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    if record.get("sealed") or record.get("armed") != str(call.get("tool_use_id") or "") \
            or not quick_seal.theirs(record, tool):
        return False
    quick_seal.note(spec_dir, awaiting=agent, armed=None)
    return True


def moved(call, spec_dir, fields):
    """The `post` hook's part for a call that only launched the agent; return the words to show, or ''."""
    if not back.launched_in_background(call) or not quick_record.is_quick(spec_dir):
        return ""
    transcript = run_log_reply.transcript_of(call)
    agent = transcript and os.path.basename(transcript)[len("agent-"):-len(".jsonl")]
    if fields.get("agent") == VERIFIER:
        if not agent or not awaited(call, spec_dir, agent):
            return "verifier launched in the background, so its table is not sealed"
    elif agent and fields.get("agent") in run_log_reply.REPLIES:
        quick_record.save(spec_dir, KEY, {**latest(spec_dir), name_of(fields): [agent, False]})
    else:
        return ""
    quick_record.save(slot(agent), KEY, {"spec": spec_dir, "fields": fields})
    if fields["agent"] == VERIFIER:
        return "the verifier is in the background; its table is sealed when it stops"
    return "its end is taken up when it stops"


def written(transcript, path):
    """Return the text of the last Write of the file in a sub-agent's transcript, or None."""
    found = None
    for row in run_log_reply.rows(transcript):
        for block in blocks(row):
            given = block.get("input")
            if block.get("type") == "tool_use" and block.get("name") == "Write" and isinstance(given, dict) \
                    and os.path.realpath(str(given.get("file_path"))) == os.path.realpath(path):
                found = given.get("content")
    return found


def seal_late(spec_dir, agent, transcript, wrote):
    """The verifier that was moved to the background stopped: seal the table it wrote, once; return the words.

    Meanwhile the lead was free to write, so the table is sealed only as the verifier's own transcript last wrote it,
    and not when the lead sent it a message (wrote)."""
    record = quick_seal.held(spec_dir)
    if record.get("sealed") or record.get("awaiting") != agent:
        return ""
    quick_seal.note(spec_dir, awaiting=None)
    table = os.path.join(spec_dir, "verify.md")
    why = "the verifier was sent a message while it ran" if wrote else ""
    if not why:
        try:
            with open(table, encoding="utf-8") as handle:
                same = handle.read() == written(transcript, table)
        except OSError:
            same = False
        why = "" if same else "verify.md is not the file the verifier wrote with the Write tool"
    if why:
        quick_seal.note(spec_dir, late=why)
        return f"table not sealed: {why}"
    return quick_seal.sealed_now(spec_dir, "stop")


def messaged(path, agent):
    """Say whether the lead sent the agent a message, read from the session transcript."""
    return any(block.get("type") == "tool_use" and block.get("name") == "SendMessage"
               and isinstance(block.get("input"), dict) and str(block["input"].get("to", "")).endswith(agent)
               for row in run_log_reply.rows(path) for block in blocks(row))


def stop(call):
    """A sub-agent stopped: seal or save for it when it is one this run waits for; return the lines to show."""
    agent = call.get("agent_id")
    if not isinstance(agent, str) or not run_log_reply.SAFE_ID.fullmatch(agent):
        return []
    held = quick_record.entry(slot(agent), KEY)
    if not held or str(call.get("agent_type", "")).split(":")[-1] != held["fields"]["agent"]:
        return []
    quick_record.save(slot(agent), KEY, None)  # once: a second stop, or the agent resumed, finds nothing
    spec, fields = held["spec"], held["fields"]
    transcript = run_log_reply.agent_transcript(call.get("transcript_path"), agent)
    if fields["agent"] == VERIFIER:
        said = seal_late(spec, agent, transcript, messaged(call.get("transcript_path"), agent))
        return [said] if said else []
    name = name_of(fields)
    if latest(spec).get(name, [None])[0] != agent:
        return []
    forget(spec, name)
    text = run_log_reply.handed_back(transcript) or str(call.get("last_assistant_message") or "").strip()
    return run_log_reply.save(fields, text, transcript)
