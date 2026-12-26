"""What the pre-tool hook reads from a file-tool call and from a person's step (H5 split of loop_gate.py)."""
import json
import os
import re

import gate_agents
import gate_bootstrap
import gate_confread
import gate_folders
import gate_layout2
import gate_records_carried
import gate_trust
import person_step
from gate_gitrepo import hooks_folders, known
from loop_gate_judge import Judge


FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def websocket_monitor(payload):
    """Say whether a Monitor call opens a WebSocket (a ws object, no command): it runs no shell, so there is nothing to
    judge. A Monitor call with neither a command nor a ws object is not this, and the hook refuses it unread."""
    given = payload.get("tool_input")
    return payload.get("tool_name") == "Monitor" and isinstance(given, dict) and "command" not in given \
        and isinstance(given.get("ws"), dict)


def path_key(key):
    """Return how a file-tool input key names paths: "many" for one ending in paths, "one" for one ending in path, file
    or notebook, or target (any case), else ""."""
    name = key.lower() if isinstance(key, str) else ""
    one = name.endswith(("path", "file", "notebook")) or name == "target"
    return "many" if name.endswith("paths") else "one" if one else ""


def path_values(found, kind=""):
    """Return the value of every path key a file-tool input carries (path, file_path, paths, target, ...), nested
    ones too, and each item of a paths list; a value that is not text (a list under a one-path key) comes back as it
    is, so the caller refuses it."""
    if kind == "many" and isinstance(found, list):
        return [value for item in found for value in path_values(item, "one")]
    if kind:
        return [found]
    if isinstance(found, list):
        return [value for item in found for value in path_values(item)]
    if isinstance(found, dict):
        return [value for key, item in found.items() if item is not None for value in path_values(item, path_key(key))]
    return []


def file_judged(tool, path, repo, payload=None):
    """Return the hook's refusal for a file-tool call on one of the loop's own state files, else nothing.

    The hook matcher sends Write, Edit, MultiEdit and NotebookEdit calls here; a tool it does not name is not seen.
    """
    if not path:
        return ""
    judge_ = Judge()
    judge_.start = repo
    gate_folders.look(repo, path)
    target, how = os.path.expanduser(path), f"the {tool} tool"
    found = judge_.specs_files([target], repo, how) + gate_trust.protected([target], repo, how, known, hooks_folders)
    found += gate_records_carried.line_lost(tool, (payload or {}).get("tool_input"), repo)
    own = judge_.feature_session()
    found += gate_layout2.reach_findings([target], "", repo, own, how) if own else []
    return "Engineering loop: refused.\n" + "\n".join(f"- {item}" for item in found) if found else ""


POWERSHELL_REFUSAL = ("Engineering loop: refused. The loop's gate reads only Bash commands, not PowerShell, so it "
                      "cannot judge a call that runs in, or names a path in, a repo it watches. Run it with the Bash "
                      "tool (on Windows that is Git Bash: install Git for Windows if it is missing).")


# The read-back runs before every shell command (make and npm run git); the person's step that records the settings is
# the one command it lets through, to its prompt.
_WORD = r"""(?:"[^"$`\\\n]*"|'[^'\n]*'|[^\s"'$`\\;&|<>()]+)"""
_SCRIPT = r"""(?:"[^"$`\\\n]*loop_gate\.py"|'[^'\n]*loop_gate\.py'|[^\s"'$`\\;&|<>()=]*loop_gate\.py)"""
# The refusal prints the command with the script's path and the repo in double quotes, so the quoted form is read too.
# One physical line (spaces and tabs only between words, never a newline), no assignment before the script.
ACCEPT_CONFIG = re.compile(
    rf"[ \t]*(?:(?:python[\d.]*|py[ \t]+-3)[ \t]+)?(?P<script>{_SCRIPT})[ \t]+accept-config"
    rf"(?:[ \t]+--repo[ \t]+{_WORD})?[ \t]*\Z")


def accepts_config(command, folder):
    """Say whether a command is the one printed step that records the protected git settings: a single line, no
    assignment, and a script that resolves to this plugin's own loop_gate.py (read from the folder it runs in)."""
    found = ACCEPT_CONFIG.match(command)
    if not found:
        return False
    word = found.group("script")
    word = word[1:-1] if word[:1] in "\"'" and word[-1:] == word[:1] else word
    return person_step.own_script(word, "loop_gate.py", folder)


def person_steps(command, repo):
    """Return (script, words, folder) for each person's step a command runs, read as the gate reads it, wrappers and
    the scripts it runs included."""
    judge_ = Judge()
    judge_.run(command, repo)
    return list(dict.fromkeys((script, tuple(words), folder) for script, words, folder in judge_.steps))


def person_step_answer(payload, command, repo):
    """Send a person's step to the person's permission prompt with a one-use grant; return a refusal, or "" when it
    is no step or the prompt was asked for (the hook never answers allow)."""
    try:
        steps = person_steps(command, repo)
    except Exception as error:  # noqa: BLE001 - a step the gate cannot read is not sent to the prompt
        return ("Engineering loop: refused. The gate could not read whether this command runs a person's step "
                f"({type(error).__name__}: {error}).") if re.search(r"check_backlog|project_run", command) else ""
    if not steps:
        return ""
    if len(steps) > 1:
        return "Engineering loop: refused. Run one person's step per command, so the prompt names what you allow."
    script, words, folder = steps[0]
    refused = person_step.mode_refusal(payload.get("permission_mode"), gate_agents.STATE["agent"], command)
    if refused:
        return refused
    if person_step.LIVE.search(command) or any(person_step.LIVE.search(word) for word in words):
        return ("Engineering loop: refused. A person's step is allowed at the prompt only when its words are "
                "written out, with no $ or ` the shell would still change: the prompt must show what runs.")
    words = [os.path.expanduser(word) if word == "~" or word.startswith("~/") else word for word in words]
    try:
        person_step.write_grant(script, words, folder, command, payload.get("tool_use_id"), payload.get("session_id"))
    except OSError as error:
        return f"Engineering loop: refused. The grant for this person's step could not be written ({error})."
    reason = person_step.ask_reason(script, words, os.path.join(os.path.dirname(os.path.abspath(person_step.__file__)),
                                                                script))
    if words[0] == "accept-config":  # the prompt names each setting it records, read now
        reason += " What it records: " + " ".join(gate_confread.pending(folder)) + " (a person's check of git config)."
    if words[0] in ("remove", "git-hooks"):  # the prompt is the one question, so it lists what goes and stays
        import onboard_remove  # here: only a removal's prompt needs it
        reason += " " + onboard_remove.said(folder, words)
    ask(reason)
    return ""


def ask(reason):
    """Print the hook's answer that sends a call to the person's permission prompt, with the reason it shows."""
    gate_agents.STATE["asked"] = True
    decision = {"permissionDecision": "ask", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))


def say_waiting(payload, reason):
    """Hand the person the lines a step left for this session (lean_said), where the gate lets the call through and has
    nothing to say: an answer of its own goes out alone, and the lines wait for the next call. Claude Code's hook only;
    no failure here is an answer to the call."""
    if reason or gate_agents.named(gate_agents.STATE["agent"]) or gate_agents.STATE["denied"] \
            or gate_agents.STATE.get("asked"):
        return
    try:
        import lean_said
        lean_said.hand_out(payload)
    except Exception:  # noqa: BLE001 - the last message holds what was not shown
        pass


def bootstrap_answer(facts):
    """Send the bootstrap push gate_bootstrap.candidate found to the person's permission prompt, which names what it
    pushes (the prompt was asked for: the hook never answers allow)."""
    ask(gate_bootstrap.ask_reason(facts))
    return ""
