"""The small helpers of the config read-back: the git environment, the seen marker, and the comparison."""
import hashlib
import os

import gate_records
import interpreter
import loop_paths
from gate_confread_keys import BARE

class Unreadable(Exception):
    """git could not give the repo's settings; hard when git itself timed out or could not be run."""

    def __init__(self, why, hard=False):
        super().__init__(why)
        self.hard = hard


def environment():
    """Return the environment git runs in here: no GIT_* variable (the agent's own), no system or global file."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0"})
    return env


def marker_path(git_dir):
    """Return the file that says the gate has read this repo's settings: a second record, in a folder of its own, so
    deleting the baseline file alone does not make the repo a first sight again."""
    name = hashlib.sha256(git_dir.encode("utf-8")).hexdigest()[:32]
    return os.path.join(loop_paths.home(), gate_records.SEEN_DIR, name)


def shown(values):
    """Return a key's values as one short phrase for a finding."""
    return "not set" if not values else ", ".join(repr(value[:50]) for value in values[-2:])


def changes(old, now):
    """Return [(what, old values, new values)] where the new reading differs from the old in a way to refuse."""
    found = []
    if now["bare"] != old.get("bare"):
        found.append((BARE, [str(old.get("bare")).lower()], [str(now["bare"]).lower()]))
    for key, values in now["keys"].items():
        before = old.get("keys", {}).get(key, [])
        if (values[-1] != (before[-1] if before else None)) or set(values) - set(before):
            found.append((key, before, values))
    for directive in sorted(set(now["includes"]) - set(old.get("includes", []))):
        key, _, value = directive.partition("=")
        found.append((key, [], [value]))
    return found


def unreadable_finding(folder, why):
    """Return the refusal for a known loop folder git cannot answer for."""
    return (f"{os.path.realpath(folder)} is a known loop repo, but git cannot read its settings ({why}). No rule of "
            "the loop is judged until a person repairs it.")


def unsettled(state, old, now):
    """Return whether the baseline holds no usable reading of this repo to compare the new one with."""
    return state == "unreadable" or not isinstance(old, dict) or set(old) != set(now)


def accept_command(folder):
    """Return the command text that records a repo's settings, with this machine's interpreter and the script's path."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_gate.py")
    if os.name == "nt":  # bash reads a backslash in a path as an escape, and the prompt's reading takes none in a word
        script, folder = script.replace("\\", "/"), folder.replace("\\", "/")
    return f'{interpreter.command()} "{script}" accept-config --repo "{folder}"'


def accept_advice(folder):
    """Return what a person does about a refusal: allow the step at the app's prompt, or run it in their terminal."""
    return (f"a person who made the change accepts it: the agent runs `{accept_command(folder)}` with its Bash tool "
            "and the person reads the prompt and chooses Allow, or the person runs it in their own terminal")
