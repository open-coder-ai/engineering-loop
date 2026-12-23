"""What the pre-tool hook reads from a file-tool call and from a person's step (H5 split of loop_gate.py)."""
import json
import os
import re

import gate_agents
import gate_bootstrap
import gate_confread
import gate_layout2
import gate_readings
import gate_trust
import loop_paths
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


def file_judged(tool, path, repo):
    """Return the hook's refusal for a file-tool call on one of the loop's own state files, else nothing.

    The hook matcher sends Write, Edit, MultiEdit and NotebookEdit calls here; a tool it does not name is not seen.
    """
    if not path:
        return ""
    judge_ = Judge()
    judge_.start = repo
    target, how = os.path.expanduser(path), f"the {tool} tool"
    found = judge_.specs_files([target], repo, how) + gate_trust.protected([target], repo, how, known, hooks_folders)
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


def keep_steps(command, repo, judge_):
    """In a hook call, keep the steps of the verdict's first reading of a command: the person-step check reads the same
    command in the same folder, and would ask git every question of the verdict again."""
    kept = loop_paths.GIT_CACHE
    if kept is not None and not gate_readings.READING["git_bash"]:
        kept[("person steps", command, repo)] = list(judge_.steps)


def person_steps(command, repo):
    """Return (script, words, folder) for each person's step a command runs, read as the gate reads it, wrappers and
    the scripts it runs included."""
    steps = (loop_paths.GIT_CACHE or {}).get(("person steps", command, repo))
    if steps is None:
        judge_ = Judge()
        judge_.run(command, repo)
        steps = judge_.steps
    return list(dict.fromkeys((script, tuple(words), folder) for script, words, folder in steps))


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
    ask(reason)
    return ""


def ask(reason):
    """Print the hook's answer that sends a call to the person's permission prompt, with the reason it shows."""
    decision = {"permissionDecision": "ask", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))


def bootstrap_answer(facts):
    """Send the bootstrap push gate_bootstrap.candidate found to the person's permission prompt, which names what it
    pushes (the prompt was asked for: the hook never answers allow)."""
    ask(gate_bootstrap.ask_reason(facts))
    return ""
