"""A quick run's sub-agent that the client moved to the background: what its end still does.

The Agent hook's `post` sees only the move, with the agent's id, which is noted for the repository. When the lead next
runs a stage command that needs it, the gate's `PreToolUse` hook calls at_stage(): for an agent the client has reported
as completed, the verifier's table is sealed, or the report saved, once, and only the latest agent of its kind.
"""
import os
import shlex

import agent_seal
import loop_paths
import quick_record
import quick_seal
import run_log_background as back
import run_log_reply
from onboard_rules import facts
from run_log_notice import blocks, notices

KEY, HERE = "quick_late", "quick_late_run"
VERIFIER = "verifier-agent"
WAITING = ("sealed", "seal", "brief", "review", "ship")  # the stages that need what a sub-agent left


def latest(spec_dir):
    """Return {reply file: [agent id, said, RUN-LOG fields]} of the read-only agents now in the background."""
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
    quick_record.save(spec_dir, KEY, {**held, name: [held[name][0], True, held[name][2]]})
    return True


def top(folder):
    """Return the repository a folder is in, or the folder."""
    return loop_paths.git(folder, "rev-parse", "--show-toplevel") or folder


def awaited(call, spec_dir, agent):
    """Say whether the call is the verifier the last `verify` printed, and if so wait for that agent's end."""
    record = quick_seal.held(spec_dir)
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    if record.get("sealed") or record.get("armed") != str(call.get("tool_use_id") or "") \
            or not quick_seal.theirs(record, tool, call.get("cwd")):
        return False
    quick_seal.note(spec_dir, awaiting=agent, armed=None, launch=str(call.get("tool_use_id") or ""))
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
        said = "the verifier is in the background; `sealed` seals its table once it has ended"
    elif agent and fields.get("agent") in run_log_reply.REPLIES:
        noted = {**fields, "launch": str(call.get("tool_use_id") or "")}
        quick_record.save(spec_dir, KEY, {**latest(spec_dir), name_of(fields): [agent, False, noted]})
        said = "its report is taken up by the next stage command after it ends"
    else:
        return ""
    quick_record.save(top(call.get("cwd") or "."), HERE, {"spec": spec_dir})
    return said


def endings(path, launch, agent):
    """Return the status of each completion notice the client wrote for a launch, oldest first (the test the run log
    closes a background start by); none while it runs."""
    lines = back.read_transcript(path)[0]
    return [one["status"] for one in notices(lines) if back.matches(launch, {"agent_id": agent}, one)]


def messaged(path, launch):
    """Say whether the session sent any message after the launch's own Agent call: an agent is also reached by a name,
    so whom it went to is not asked. A transcript that does not show the launch cannot clear it."""
    after = False
    for row in run_log_reply.rows(path):
        for block in blocks(row):
            if block.get("type") != "tool_use":
                continue
            after = after or block.get("id") == launch
            if after and block.get("name") == "SendMessage":
                return True
    return not after


def written(transcript, path):
    """Return the text a sub-agent's transcript leaves in the file: its last Write and each Edit after it, or None."""
    found = None
    for row in run_log_reply.rows(transcript):
        for block in blocks(row):
            given = block.get("input")
            if block.get("type") != "tool_use" or not isinstance(given, dict) \
                    or os.path.realpath(str(given.get("file_path"))) != os.path.realpath(path):
                continue
            if block.get("name") == "Write":
                found = given.get("content")
            elif block.get("name") == "Edit" and isinstance(found, str):
                old, new = str(given.get("old_string")), str(given.get("new_string"))
                found = found.replace(old, new, -1 if given.get("replace_all") else 1) if old else found
    return found


def said_last(transcript):
    """Return the last text a sub-agent wrote, for a client with no hand-back call."""
    found = ""
    for row in run_log_reply.rows(transcript):
        if row.get("type") == "assistant":
            found = "\n".join(str(block.get("text")) for block in blocks(row) if block.get("type") == "text") or found
    return found.strip()


def seal_late(spec_dir, path):
    """The verifier that was moved to the background has ended: seal the table it wrote, once; return the words.

    Meanwhile the lead was free to write, so the table is sealed only as the verifier's own transcript last wrote it,
    byte for byte, and not when any message was sent after it was started. An end reported again (the client wakes an
    agent whose own background command finished) is honest: the last status counts."""
    record = quick_seal.held(spec_dir)
    agent = record.get("awaiting")
    ends = endings(path, record.get("launch"), agent) if agent and not record.get("sealed") else []
    if not ends:
        return ""
    quick_seal.note(spec_dir, awaiting=None)  # one look: what it finds stands until a new `verify`
    table = os.path.join(spec_dir, "verify.md")
    why = f"the verifier ended as {ends[-1]}" if ends[-1] not in back.COMPLETED else \
        "a message was sent after the verifier started" if messaged(path, record.get("launch")) else ""
    if not why:
        wrote = written(run_log_reply.agent_transcript(path, agent), table)
        try:
            with open(table, "rb") as handle:
                same = isinstance(wrote, str) and handle.read() == wrote.encode("utf-8")
        except OSError:
            same = False
        why = "" if same else "verify.md is not what the verifier wrote with the Write and Edit tools"
    if why:
        quick_seal.note(spec_dir, late=why)
        return f"table not sealed: {why}"
    return quick_seal.sealed_now(spec_dir, "late")


def save_late(spec_dir, path):
    """Save the report of each background reviewer or critic that has ended; return the lines."""
    said = []
    for name, (agent, _, fields) in latest(spec_dir).items():
        ends = endings(path, fields["launch"], agent)
        if not ends:
            continue
        forget(spec_dir, name)
        transcript = run_log_reply.agent_transcript(path, agent)
        if ends[-1] in back.COMPLETED:
            text = run_log_reply.handed_back(transcript) or said_last(transcript)
            said += run_log_reply.save(fields, text, transcript)
            agent_seal.late(fields, text, transcript)
    return said


def asks(command):
    """Say whether a command line runs this plugin's stage script for a stage that needs a sub-agent's work."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    mine = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), facts()["stages"]))
    return any(word.endswith(facts()["stages"]) and after in WAITING and os.path.realpath(word) == mine
               for word, after in zip(words, words[1:]))


def at_stage(payload, command, repo):
    """The gate's hook lets such a command through: take up what has ended meanwhile."""
    path = payload.get("transcript_path")
    if not isinstance(path, str) or not asks(command):
        return
    held = quick_record.entry(top(repo), HERE)
    if held:
        seal_late(held["spec"], path)
        save_late(held["spec"], path)
