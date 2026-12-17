"""A person's step allowed at the agent app's own permission prompt: the hook's one-use grant, and its use by the step.

Fourteen commands are a person's: `check_backlog.py approve`, `loop_features.py ship`, `project_step.py reopen`,
`loop_gate.py accept-config`, `project_run.py` `accept`, `amend`, `unpark`, `clear-session`, `resume --lift-stop` and
`resume --approval`, `close_review.py accept-finding`, `preflight_accept.py accept-check`, `dry_run.py clean
--failed-too` and `onboard.py doctor --fix`; `amend --cancel` is `amend` too. In a person's own terminal they run as
they always have. (The bootstrap push, `git push origin <default>`, is the same prompt, no grant.)
In an agent's shell they run only with a grant the plugin's PreToolUse hook wrote when it sent that exact command to
the person's permission prompt (answer `ask`): the person's Allow is the step. A grant names one command line (the
script, its words and the folder it runs in), lasts GRANT_SECONDS, is used once, and is one file per line in GRANT_DIR
(one live grant per session, valid only for the session that asked). It guards a cooperating agent only (SECURITY.md).
"""
import hashlib
import json
import os
import re
import tempfile
import time

try:  # read once here: a missing module (Windows) is searched for on every import, and home() runs for every word
    import pwd
except ImportError:
    pwd = None

import loop_paths
import person_step_lock
from person_step_lock import (  # noqa: F401
    LOCK_NAME,
    LOCK_STALE,
    LOCK_TRIES,
    LOCK_WAIT,
    GrantError,
    stale,
    take_over,
)
from person_step_text import ASK_MODES, WHAT, ask_reason, mode_refusal, target  # noqa: F401

STEPS = {"check_backlog.py": ("approve",), "project_run.py": ("accept", "amend", "unpark", "clear-session", "resume"),
         "loop_features.py": ("ship",), "project_step.py": ("reopen",), "loop_gate.py": ("accept-config",),
         "close_review.py": ("accept-finding",), "preflight_accept.py": ("accept-check",), "dry_run.py": ("clean",),
         "onboard.py": ("doctor",)}
FLAGGED = {"resume": ("--lift-stop", "--approval"), "clean": ("--failed-too",), "doctor": ("--fix",)}  # + a word
GRANT_NAME = "person-step-grant.json"
USED_NAME = "person-step-grant.used.json"
GRANT_NAMES = (GRANT_NAME, USED_NAME)
GRANT_DIR = "person-step-grants"  # one file per command line: <GRANT_DIR>/<line digest[:32]>.json, used: .used.json
LINE_GRANTS = True  # one file per line in GRANT_DIR, which the gate protects; False reads only the old global file
SESSION_ENV = "CLAUDE_CODE_SESSION_ID"  # measured: a Bash child sees the id the hook payload's session_id carries
GRANT_SECONDS = 600
PYTHON = re.compile(r"python[\d.]*w?|py|pypy[\d.]*")
PYTHON_VALUE_FLAGS = ("-W", "-X", "--check-hash-based-pycs")
LIVE = re.compile(r"[$`]")  # a word the shell would still change: the prompt would not show what runs


def home():
    """Return the loop's home for grants: ENGINEERING_LOOP_HOME, else the account's own home folder from the password
    database, never $HOME, which a command can set: a grant is read from where the command did not choose."""
    if os.environ.get(loop_paths.ENV_HOME):
        return os.environ[loop_paths.ENV_HOME]
    try:
        base = pwd.getpwuid(os.getuid()).pw_dir
    except (AttributeError, KeyError, OSError):  # no pwd module (Windows), or no entry for this account
        base = os.path.expanduser("~")
    return os.path.join(base, ".engineering-loop")


def grant_path(name=GRANT_NAME):
    """Return where the grant (or the used one) is kept: the person's own loop folder, outside every repo."""
    return os.path.join(home(), name)


def step_of(tokens):
    """Return (script, its words after the script) when a simple command runs a person's step, else None.

    The first word after the script is its command (none of them has an option before it).
    """
    called = script_call(tokens, STEPS)
    if not called or not called[1] or called[1][0] not in STEPS[called[0]]:
        return None
    flags = FLAGGED.get(called[1][0])
    return called if flags is None or any(word.split("=")[0] in flags for word in called[1][1:]) else None


def script_call(tokens, names):
    """Return (script, its words after the script) when a simple command runs one of the named scripts, else None.

    A python interpreter with its options, then the script's path; or the script itself as the program; or -m and
    the module's name.
    """
    found = locate_script(tokens, names)
    return (found[0], found[2]) if found else None


def script_word(tokens, names=None):
    """Return the word that names the script a simple command runs (its path as written; None for -m and its module
    name), or None when the command runs none of the named scripts (a person's steps by default)."""
    found = locate_script(tokens, STEPS if names is None else names)
    return found[1] if found else None


def locate_script(tokens, names):
    """Return (script, the word that names it or None for -m, its words after it) or None; see script_call."""
    def named(word):
        """Return the script a word names among the names, else None."""
        base = re.split(r"[/\\]", word)[-1]
        return next((script for script in names if base.casefold() == script.casefold()), None)

    program = re.split(r"[/\\]", tokens[0])[-1].lower()
    program = re.sub(r"\.exe$", "", program)
    script, rest, word = named(tokens[0]), tokens[1:], tokens[0]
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
            rest, word = tokens[index + 1:], None if module else tokens[index]
    return (script, word, list(rest)) if script else None


def own_script(word, script, folder):
    """Say whether a word names this plugin's own copy of a step's script: the word, read from the folder the command
    runs in, has the real path of the file in this plugin's scripts folder. Another file of the same name, a
    relative name that leads to one, and -m (no word) are look-alikes."""
    if not word or LIVE.search(word):
        return False
    path = os.path.expanduser(word)
    path = path if os.path.isabs(path) else os.path.join(folder or "", path)
    ours = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    return os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(ours))


def line_digest(script, words, folder):
    """Return the sha256 that names one step's command line: the script, its words and the folder it runs in."""
    text = json.dumps({"script": script, "words": list(words), "folder": os.path.realpath(folder)}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def line_dir():
    """Return the folder of per-line grants, in the person's own loop folder."""
    return os.path.join(home(), GRANT_DIR)


def line_path(digest, used=False):
    """Return where one command line's grant (or its used copy) is kept: named by the line's digest."""
    return os.path.join(line_dir(), digest[:32] + (".used.json" if used else ".json"))


def write_file(path, record, prefix):
    """Write a record as json, whole or not at all (temporary file, then replace)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=prefix + ".", suffix=".tmp")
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


def drop_session_grants(session_id, keep):
    """Delete the unused per-line grants of one session except the file `keep`: a session is stopped at one prompt, so
    an earlier one is a grant the person denied or never answered."""
    try:
        names = os.listdir(line_dir())
    except OSError:
        return
    for name in names:
        path = os.path.join(line_dir(), name)
        if not name.endswith(".json") or name.endswith(".used.json") or path == keep:
            continue
        record = read_grant(path)[1]
        if record is not None and record.get("session_id") == session_id:
            try:
                os.remove(path)
            except OSError:
                pass


def grants_locked():
    """Hold the grant folder's lock (person_step_lock.grants_locked)."""
    return person_step_lock.grants_locked(line_dir())


def write_grant(script, words, folder, command, tool_use_id, session_id, line=None):
    """Record a one-use grant for this step's command line.

    One global file that replaces any earlier grant, used or not; or, with `line` (default LINE_GRANTS), one file for
    this line, after deleting the session's other unused grants. A per-line grant needs the asking session's id: with
    none it is not written (GrantError), so it cannot be used by any session.
    """
    line = LINE_GRANTS if line is None else line
    digest = line_digest(script, words, folder)
    record = {"step": f"{script} {words[0]}", "line_sha256": digest,
              "command_sha256": hashlib.sha256(command.encode("utf-8", "surrogatepass")).hexdigest(),
              "tool_use_id": str(tool_use_id or ""), "session_id": str(session_id or ""), "granted_at": time.time()}
    if not line:
        write_file(grant_path(), record, GRANT_NAME)
        return record
    if not record["session_id"]:
        raise GrantError("the hook payload names no session, so the grant could not be bound to one")
    path = line_path(digest)
    with grants_locked():
        drop_session_grants(record["session_id"], path)
        write_file(path, record, GRANT_NAME)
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


def use_grant(script, words, folder=None, now=None, environ=None):
    """Use the grant for this command line: return None when it was fresh and matched (it is now used), else why not.

    It is marked used (moved aside) before the step acts, so it never serves twice; a grant for another command line
    is left as it is. A per-line grant (LINE_GRANTS) is valid only for the session that asked: this process's session
    id (SESSION_ENV) must equal the grant's, and a process with none is refused; no other file is read then, so a
    shell with no session id has no grant to use. The old global grant (LINE_GRANTS off) is checked the same way only
    when both ids are known (best-effort: a hook that sent no id, or a shell that cannot read its own, is not
    refused here).
    """
    digest = line_digest(script, words, folder or os.getcwd())
    line = LINE_GRANTS
    path = line_path(digest) if line else grant_path()
    raw, record = read_grant(path)
    if record is None:
        return "no grant from the app's permission prompt is waiting"
    if record.get("line_sha256") != digest:
        return "the waiting grant is for another command line"
    granted = record.get("granted_at")
    age = (now or time.time()) - granted if isinstance(granted, (int, float)) else None
    if age is None or not -5 <= age <= GRANT_SECONDS:
        return f"the waiting grant is not from the last {GRANT_SECONDS // 60} minutes"
    asked, mine = record.get("session_id"), (os.environ if environ is None else environ).get(SESSION_ENV)
    if line and (not asked or not mine) or asked and mine and asked != mine:
        return "the waiting grant was asked for by another session, or this shell's session is not known"
    used = line_path(digest, used=True) if line else grant_path(USED_NAME)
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
