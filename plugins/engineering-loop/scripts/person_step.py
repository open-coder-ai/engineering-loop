"""A person's step allowed at the agent app's own permission prompt: the hook's one-use grant, and its use by the step.

Five commands are a person's: `check_backlog.py approve`, and `project_run.py` `accept`, `unpark`, `clear-session`
and `resume --lift-stop`. In a
person's own terminal they run as they always have. In an agent's shell they run only with a grant the plugin's
PreToolUse hook wrote when it sent that exact command to the person's permission prompt (answer `ask`): the person's
Allow is the step. A grant names one command line (the script, its words and the folder it runs in), lasts
GRANT_SECONDS, is used once, and is replaced by the next. It guards a cooperating agent only (SECURITY.md).
"""
import hashlib
import json
import os
import re
import tempfile
import time

import loop_paths

STEPS = {"check_backlog.py": ("approve",), "project_run.py": ("accept", "unpark", "clear-session", "resume")}
FLAGGED = {"resume": "--lift-stop"}  # a command that is a person's step only with this word: plain resume is not
GRANT_NAME = "person-step-grant.json"
USED_NAME = "person-step-grant.used.json"
GRANT_NAMES = (GRANT_NAME, USED_NAME)
GRANT_SECONDS = 600
ASK_MODES = ("default", "acceptEdits", "auto", "plan")  # the modes in which a call that asks reaches a person
PYTHON = re.compile(r"python[\d.]*w?|py|pypy[\d.]*")
PYTHON_VALUE_FLAGS = ("-W", "-X", "--check-hash-based-pycs")
LIVE = re.compile(r"[$`]")  # a word the shell would still change: the prompt would not show what runs
WHAT = {
    "approve": "approve the project folder {target}: check it, then write approval.json with the hash of each file "
               "and the settings it sets",
    "accept": "accept the project's status files and tests lock in {target} as they are now, after a hand edit",
    "unpark": "accept the committed tests lock of parked item {target}, so resume delivers it after every check "
              "runs again",
    "clear-session": "close the session launch a killed run left for item {target}, so the item can run again; "
                     "check first that no agent session of that item is still running",
    "resume": "lift the stop you made in {target}, so the agent's next resume carries the project on",
}


def grant_path(name=GRANT_NAME):
    """Return where the grant (or the used one) is kept: the person's own loop folder, outside every repo."""
    return os.path.join(loop_paths.home(), name)


def script_word(name):
    """Return the step script a program word names (check_backlog.py, project_run.py), else None."""
    base = re.split(r"[/\\]", name)[-1]
    return next((script for script in STEPS if base.casefold() == script.casefold()), None)


def step_of(tokens):
    """Return (script, its words after the script) when a simple command runs a person's step, else None.

    The first word after the script is its command (none of them has an option before it).
    """
    called = script_call(tokens, STEPS)
    if not called or not called[1] or called[1][0] not in STEPS[called[0]]:
        return None
    return called if FLAGGED.get(called[1][0]) in (None, *called[1][1:]) else None


def script_call(tokens, names):
    """Return (script, its words after the script) when a simple command runs one of the named scripts, else None.

    A python interpreter with its options, then the script's path; or the script itself as the program; or -m and
    the module's name.
    """
    def named(word):
        """Return the script a word names among the names, else None."""
        base = re.split(r"[/\\]", word)[-1]
        return next((script for script in names if base.casefold() == script.casefold()), None)

    program = re.split(r"[/\\]", tokens[0])[-1].lower()
    program = re.sub(r"\.exe$", "", program)
    script, rest = named(tokens[0]), tokens[1:]
    if not script and PYTHON.fullmatch(program):
        index, module = 1, False
        while index < len(tokens) and tokens[index].startswith("-") and tokens[index] != "-":
            flag = tokens[index]
            if flag == "--":
                index += 1
                break
            if flag == "-m" or flag.startswith("-") and not flag.startswith("--") and flag.endswith("m"):
                module = True
                index += 1
                break
            if re.fullmatch(r"-[A-Za-z]*c.*", flag):
                return None  # code given inline is not a script call
            index += 2 if flag in PYTHON_VALUE_FLAGS else 1
        if index < len(tokens):
            script = named(tokens[index] + ".py" if module else tokens[index])
            rest = tokens[index + 1:]
    return (script, list(rest)) if script else None


def line_digest(script, words, folder):
    """Return the sha256 that names one step's command line: the script, its words and the folder it runs in."""
    text = json.dumps({"script": script, "words": list(words), "folder": os.path.realpath(folder)}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def target(words):
    """Return what a step acts on, as the prompt names it: the folder approved, the repo, or the parked item."""
    def value(flag):
        for index, word in enumerate(words):
            if word == flag and index + 1 < len(words):
                return words[index + 1]
            if word.startswith(flag + "="):
                return word[len(flag) + 1:]
        return None
    if words[0] == "approve":
        folder = next((word for word in words[1:] if not word.startswith("-") and word != value("--by")), "?")
        return f"{folder} as {value('--by') or '?'}"
    if words[0] in ("unpark", "clear-session"):
        return f"{value('--item') or '?'} in repo {value('--repo') or '.'}"
    return f"repo {value('--repo') or '.'}"


def ask_reason(script, words):
    """Return the text the person reads in the permission prompt: what the step does, for what, that it is theirs."""
    what = WHAT[words[0]].format(target=target(words))
    return (f"Engineering loop: a person's step ({script} {words[0]}). Allowing it is your decision as the person: "
            f"it will {what}. Choose Allow only if you have read what it accepts; Deny and it does not run.")


def mode_refusal(mode):
    """Return the refusal for a permission mode in which no prompt is assured, else None."""
    if mode in ASK_MODES:
        return None
    return ("Engineering loop: refused. This is a person's step, approved only at the app's permission prompt, and "
            f"in permission mode {mode or 'unknown'} no prompt is assured. Switch to default, acceptEdits, auto or "
            "plan mode and run it again, or run it yourself in your own terminal.")


def write_grant(script, words, folder, command, tool_use_id, session_id):
    """Record a one-use grant for this step's command line; it replaces any earlier grant, used or not."""
    path = grant_path()
    record = {"step": f"{script} {words[0]}", "line_sha256": line_digest(script, words, folder),
              "command_sha256": hashlib.sha256(command.encode("utf-8", "surrogatepass")).hexdigest(),
              "tool_use_id": str(tool_use_id or ""), "session_id": str(session_id or ""), "granted_at": time.time()}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=GRANT_NAME + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(record, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return record


def read_grant(path):
    """Return (the grant file's bytes, its record) or (None, None) when it is missing or not a grant."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(1 << 16)
        record = json.loads(raw)
    except (OSError, ValueError):
        return None, None
    return (raw, record) if isinstance(record, dict) else (None, None)


def use_grant(script, words, folder=None, now=None):
    """Use the grant for this command line: return None when it was fresh and matched (it is now used), else why not.

    It is marked used (moved aside) before the step acts, so it never serves twice; a grant for another command line
    is left as it is.
    """
    path = grant_path()
    raw, record = read_grant(path)
    if record is None:
        return "no grant from the app's permission prompt is waiting"
    if record.get("line_sha256") != line_digest(script, words, folder or os.getcwd()):
        return "the waiting grant is for another command line"
    granted = record.get("granted_at")
    age = (now or time.time()) - granted if isinstance(granted, (int, float)) else None
    if age is None or not -5 <= age <= GRANT_SECONDS:
        return f"the waiting grant is not from the last {GRANT_SECONDS // 60} minutes"
    used = grant_path(USED_NAME)
    try:
        os.replace(path, used)
        with open(used, "rb") as handle:
            if handle.read(1 << 16) != raw:
                return "the grant changed while it was read"
    except OSError as error:
        return f"the grant could not be marked used ({error})"
    return None


def refusal(word, signal, why):
    """Return the refusal a step prints in an agent's shell without a usable grant."""
    return (f"{word} is for a person's own terminal, or the app's permission prompt; this shell is an agent's "
            f"({signal} is set) and {why}. Run the step with the agent's Bash tool and choose Allow at the prompt, "
            "or run it yourself in your own terminal")
