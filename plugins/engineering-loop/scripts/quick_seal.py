"""The quick path's results seal: taken by the hook that sees the verifier end, kept in the loop's home.

One record for each `verify`: the commit, the exact Agent call that command printed and the inputs file it wrote. The
hook seals verify.md as it is when that call returns. Nothing seals that record a second time; only `verify` opens a
new one. A run no hook ever saw (another agent program) is sealed by hand, once for each `verify`.
"""
import contextlib
import hashlib
import os

import agent_identity
import quick_record
import run_log_background
from verify_record_base import CannotJudge, text_sha256
from verify_record_table import seal

KEY = "quick_seal"  # a key of the record in the loop's home, where the gate refuses every session a write
AGAIN = "run the `verify` command again and start the verifier agent it prints"


def held(spec_dir):
    """Return the spec folder's record, or {}."""
    return quick_record.entry(spec_dir, KEY) or {}


def note(spec_dir, **changes):
    """Write changes into the record."""
    quick_record.save(spec_dir, KEY, {**held(spec_dir), **changes})


def digest(prompt):
    """Return the hash of an Agent prompt with its white space made plain."""
    return hashlib.sha256(" ".join(str(prompt).split()).encode()).hexdigest()


def cycle(spec_dir, commit, prompt, inputs):
    """Open the record of one `verify`: nothing is sealed until its verifier returns."""
    hooked = bool(held(spec_dir).get("hooked"))
    quick_record.save(spec_dir, KEY, {"commit": commit, "prompt": digest(prompt), "inputs": inputs,
                                      "inputs_sha256": text_sha256(inputs), "hooked": hooked})


def theirs(record, tool, folder=None):
    """Say whether an Agent call is the one `verify` printed, by the plugin's verifier, with its inputs as written."""
    return record.get("prompt") == digest(tool.get("prompt")) \
        and agent_identity.ours(tool.get("subagent_type"), "verifier-agent", folder) \
        and record.get("inputs_sha256") == text_sha256(record.get("inputs", ""))


def on_call(event, call, spec_dir):
    """The Agent hook's part, `pre` or `post`; return the words to show, or ''."""
    if not quick_record.is_quick(spec_dir):
        return ""
    note(spec_dir, hooked=True)
    record, use = held(spec_dir), str(call.get("tool_use_id") or "")
    if record.get("sealed"):
        return ""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    table = os.path.join(spec_dir, "verify.md")
    if event == "pre" and theirs(record, tool, call.get("cwd")):
        with contextlib.suppress(FileNotFoundError):  # only what this verifier writes is sealed
            os.replace(table, os.path.join(spec_dir, ".run", "verify.before.md"))
        note(spec_dir, armed=use, awaiting=None)
    elif event == "post" and record.get("armed") == use and theirs(record, tool, call.get("cwd")):
        if run_log_background.launched_in_background(call):
            return ""  # its end is not this call's: quick_late takes it up
        return sealed_now(spec_dir, "hook")
    return ""


def sealed_now(spec_dir, by):
    """Seal verify.md as it is and note who did; return the words to show."""
    try:
        seal(spec_dir)
    except CannotJudge as error:
        if by == "late":
            note(spec_dir, late=f"table not sealed: {error}")
        return f"table not sealed: {error}"
    note(spec_dir, sealed=text_sha256(os.path.join(spec_dir, "verify.md")), by=by, armed=None)
    return "the verifier's table is sealed"


def hand(spec_dir):
    """Seal by hand, for a run no hook saw; return (the sealed stamp line, None) or (None, why not)."""
    record = held(spec_dir)
    if not record:
        return None, f"no verifier run is recorded for this table; {AGAIN}"
    if record.get("hooked"):
        return None, f"the Agent hook runs in this run, so only the verifier's return seals; {AGAIN}"
    if record.get("sealed"):
        return None, f"this verify run was sealed once already; {AGAIN}"
    line = seal(spec_dir)
    note(spec_dir, sealed=text_sha256(os.path.join(spec_dir, "verify.md")), by="hand")
    return line, None


def findings(spec_dir, commit):
    """Return why a quick run's verify.md is not the table a verifier left for this commit."""
    record = held(spec_dir)
    if not record:
        return [f"no verifier run is recorded for this table; {AGAIN}."]
    if record.get("commit") != commit:
        return [f"verify.md verified commit {str(record.get('commit'))[:12]}, but the branch is at {commit[:12]}; "
                f"{AGAIN}."]
    if not record.get("sealed"):
        if record.get("awaiting"):
            return ["no seal yet: the verifier still runs in the background. Wait for its completion notice, then run "
                    "`sealed` again; do not start another verifier. Only if the notice has come and this still says "
                    f"so, {AGAIN}."]
        if record.get("late"):
            return [f"no seal: {record['late']}; {AGAIN}."]
        if record.get("hooked"):
            return ["no seal: the hook did not see the verifier of the last verify run return (another prompt, the "
                    f"background, a crash); {AGAIN}, in the foreground."]
        return ["no seal: no hook saw this run's agents. After the verifier returned, run the `seal` command once. "
                "A hand seal shows no change after it, not who wrote the table."]
    if record["sealed"] != text_sha256(os.path.join(spec_dir, "verify.md")):
        return [f"verify.md changed after its table was sealed; nothing seals it again: {AGAIN}."]
    if not record.get("clean"):
        return ["the verify checkout was not judged; run the `sealed` command."]
    return []
