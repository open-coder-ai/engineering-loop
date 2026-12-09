"""The read-back of a loop repo's protected git settings: what the text judge cannot see, read from the files.

The gate judges command text. A command whose text it cannot resolve (a script fed to a shell, an alias, a run-time
assembly) can still set core.bare, core.hooksPath or core.fsmonitor. This module reads the protected keys from the
repo's own config files (the repo's config, config.worktree, and every file they include), never through git and never
through the agent's environment (GIT_DIR, GIT_CONFIG_* and HOME are not read), keeps what it read the first time the
gate saw the repo, and refuses a later reading that adds or changes a value (a value only removed is not refused:
a test or a person unsetting push.default is correct work, and an unset key falls back to git's default).
The key list is gate_gitconfig's (GUARDED_KEY), plus
core.fsmonitor; this module holds no list of its own.

The first reading is the baseline: a change made before the gate first saw the repo is not found (the limit), and
husky-style tools that set core.hooksPath in a correct repo are not refused for it. A person who made a change on
purpose records it with `loop_gate.py accept-config`, a person's step (person_step): an agent's shell runs it only
after the person's Allow at the app's permission prompt. The baseline is config-baseline.json in the loop's home,
which the gate refuses every write of.

A known loop repo whose core.bare reads true, or whose git cannot name a work tree, is a refusal naming the path,
never silence. A folder the loop does not know is not read.
"""
import json
import os
import re

import gate_gitconfig
import gate_records
import loop_paths
import person_step
from gate_base import write_json_atomically

BASELINE = gate_records.BASELINE  # in the loop's home, keyed by the repo's resolved top folder
DEPTH = 10  # include files followed one inside another
FSMONITOR_KEY = re.compile(r"^core\.fsmonitor$")
SECTION = re.compile(r'^\s*\[\s*([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]\s*(.*)$')
ENTRY = re.compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:=\s*(.*))?$")
LIMIT = 4 << 20  # a config file larger than this is not read: its keys are reported as unreadable
UNREADABLE = "(unreadable)"


def watched(key):
    """Say whether a lowercased config key is one the read-back keeps."""
    return bool(gate_gitconfig.GUARDED_KEY.match(key) or FSMONITOR_KEY.match(key))


def unescape(text):
    """Return a config value: quotes dropped, escapes read, an unquoted ; or # comment cut off."""
    out, quoted, index = [], False, 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            out.append({"n": "\n", "t": "\t", "b": "\b"}.get(text[index + 1], text[index + 1]))
            index += 2
            continue
        if char == '"':
            quoted = not quoted
        elif not quoted and char in ";#":
            break
        else:
            out.append(char)
        index += 1
    return "".join(out).strip()


def parse(text):
    """Return ([(key, value)], [include path]) for a config file's text; a key is section.subsection.name, lowercased
    but for the subsection, a key with no = has the value 'true'."""
    pairs, includes, section = [], [], None
    lines = text.replace("\r\n", "\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        while line.endswith("\\") and not line.endswith("\\\\") and index < len(lines):
            line = line[:-1] + lines[index]
            index += 1
        stripped = line.strip()
        if not stripped or stripped[0] in ";#":
            continue
        opened = SECTION.match(stripped)
        if opened:
            name, sub, rest = opened.groups()
            if "." in name and sub is None:  # the old [section.sub] form: the subsection is lowercased
                name, _, sub = name.partition(".")
                sub = sub.lower()
            section = (name.lower() + ("." + sub if sub is not None else "")) if name else None
            rest = rest.strip()
            if not rest or rest[0] in ";#":
                continue
            stripped = rest
        entry = ENTRY.match(stripped)
        if section is None or not entry:
            continue
        name, value = entry.group(1).lower(), entry.group(2)
        value = "true" if value is None else unescape(value)
        key = f"{section}.{name}"
        pairs.append((key, value))
        low = key.lower()
        if low == "include.path" or re.match(r"^includeif\..+\.path$", low):
            includes.append(value)
    return pairs, includes


def account_home():
    """Return the account's home from the password database, not $HOME, which a command can set."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        return os.path.expanduser("~")


def collect(path, found, seen=(), depth=0):
    """Add the watched (key, value) pairs of a config file and of the files it includes to found, in file order."""
    real = os.path.realpath(path)
    if real in seen or depth > DEPTH:
        return
    try:
        if os.path.getsize(real) > LIMIT:
            found.append(("*", UNREADABLE + " " + os.path.basename(real)))
            return
        with open(real, encoding="utf-8", errors="replace", newline="") as handle:
            text = handle.read()
    except FileNotFoundError:
        return
    except OSError:
        found.append(("*", UNREADABLE + " " + os.path.basename(real)))
        return
    pairs, includes = parse(text)
    found.extend((key, value) for key, value in pairs if watched(key.lower()))
    for target in includes:
        if target.startswith("~/"):
            target = os.path.join(account_home(), target[2:])
        elif not os.path.isabs(target):
            target = os.path.join(os.path.dirname(real), target)
        collect(target, found, (*seen, real), depth + 1)


def git_dirs(folder):
    """Return (top folder, git dir, common git dir) found from the files as git finds them, or None when no .git
    entry is above the folder. A bare repository (HEAD and objects in the folder itself) is its own top."""
    top = os.path.realpath(folder)
    while True:
        dot = os.path.join(top, ".git")
        if os.path.lexists(dot):
            break
        if os.path.isfile(os.path.join(top, "HEAD")) and os.path.isdir(os.path.join(top, "objects")):
            return top, top, top
        parent = os.path.dirname(top)
        if parent == top:
            return None
        top = parent
    git_dir = dot
    if os.path.isfile(dot):
        try:
            with open(dot, encoding="utf-8", errors="replace") as handle:
                line = handle.read(4096).strip().partition("gitdir:")[2].strip()
        except OSError:
            return None
        if not line:
            return None
        git_dir = os.path.realpath(os.path.join(top, line))
    common = git_dir
    try:
        with open(os.path.join(git_dir, "commondir"), encoding="utf-8", errors="replace") as handle:
            common = os.path.realpath(os.path.join(git_dir, handle.read(4096).strip()))
    except OSError:
        pass
    return top, git_dir, common


def readback(folder):
    """Return (top, {key: [values]}) of the protected keys in the repo's config files, or None outside a repo."""
    found_dirs = git_dirs(folder)
    if not found_dirs:
        return None
    top, git_dir, common = found_dirs
    found = []
    collect(os.path.join(common, "config"), found)
    collect(os.path.join(git_dir, "config.worktree"), found)
    keys = {}
    for key, value in found:
        keys.setdefault(key.lower() if key != "*" else key, []).append(value)
    return top, keys


def baseline_path():
    """Return where the baseline is kept: the person's loop home."""
    return os.path.join(loop_paths.home(), BASELINE)


def load_baseline():
    """Return the stored readings by repo top, or {} when there are none or the file cannot be read."""
    try:
        with open(baseline_path(), encoding="utf-8") as handle:
            repos = json.load(handle)["repos"]
        return repos if isinstance(repos, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def store(top, keys):
    """Keep a reading as the repo's baseline; an unwritable store leaves the repo unrecorded (None), not refused."""
    repos = load_baseline()
    repos[top] = keys
    try:
        write_json_atomically(baseline_path(), {"repos": repos})
    except OSError:
        return None
    return True


def shown(values):
    """Return a reading's values as one short line."""
    return ", ".join(repr(value[:60]) for value in values) if values else "not set"


def bare_finding(top, keys):
    """Return the refusal for a known repo that reads bare, else ''."""
    if any(value.strip().lower() in ("true", "yes", "on", "1") for value in keys.get("core.bare", [])):
        return (f"{top}: core.bare is true in the repo's config, so git finds no work tree here and every rule of "
                "the loop would stop applying. A person has to set it back (git config core.bare false).")
    return ""


def findings(folder, known, record=True):
    """Return the refusals for a folder: none unless the loop knows its repo and a protected key differs from the
    baseline, the repo reads bare, or git cannot name its work tree (rev-parse: None skips that question, for the
    hook, where a git call per command is not wanted). A first sight records the baseline."""
    found = readback(folder)
    if not found or not known(folder):
        return []
    top, keys = found
    bare = bare_finding(top, keys)
    out = [bare] if bare else []
    old = load_baseline().get(top)
    if not isinstance(old, dict):
        if record and not bare:
            store(top, keys)
        return out
    for key in sorted(set(old) | set(keys)):
        before, after = old.get(key, []), keys.get(key, [])
        if set(after) - set(before) and not (key == "core.bare" and bare):  # a value added or changed, not one removed
            out.append(f"{top}: {key} changed since the loop first saw this repo (was {shown(before)}, now "
                       f"{shown(after)}). A command the gate could not read may have set it. A person who made the "
                       f"change on purpose records it with: python loop_gate.py accept-config --repo {top}")
    return out


def tree_finding(folder, known):
    """Return the refusal for a known loop folder where git cannot name a work tree, else ''."""
    if not known(folder):
        return ""
    code, _, error = loop_paths.run_git(folder, "rev-parse", "--show-toplevel")
    if code == 0:
        return ""
    line = (error.splitlines() or ["git failed"])[0]
    return (f"{os.path.realpath(folder)} is a known loop repo, but git cannot name its work tree ({line}). It may "
            "have turned bare or its config may be broken; no rule of the loop is judged until a person repairs it.")


def accept(repo, argv, known):
    """Record the repo's current protected keys as its baseline (a person's step); return the exit code."""
    import check_backlog
    signal = check_backlog.agent_signal()
    if signal:
        why = person_step.use_grant("loop_gate.py", argv)
        if why:
            print(person_step.refusal("accept-config", signal, why))
            return 1
    found = readback(repo)
    if not found or not known(repo):
        print(f"error: {repo} is not a repo the loop knows; nothing recorded")
        return 2
    top, keys = found
    bare = bare_finding(top, keys)
    if bare:
        print(f"refused: {bare}")
        return 1
    if not store(top, keys):
        print(f"error: the baseline could not be written in {loop_paths.home()}")
        return 2
    print(f"accept-config: recorded the protected git settings of {top} ({len([k for k in keys if k != '*'])} keys)")
    return 0
