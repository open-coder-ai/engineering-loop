"""The read-back of a loop repo's protected git settings: what the text judge cannot see, read as git reads it.

The gate judges command text. A command whose text it cannot resolve (a script fed to a shell, an alias, a run-time
assembly) can still set core.bare, core.hooksPath or core.fsmonitor. This module asks git for the repo's own settings
(`git config -z --list --show-scope --includes`, local and worktree scopes only, so git's own parser reads BOMs,
comments, continuation lines and `~` in an include as it will when it runs), with every GIT_* variable dropped from the
environment, so GIT_DIR and GIT_CONFIG_* cannot point it elsewhere or hide a file. HOME stays: git expands `~` from it
and will again. `git config` runs no hook and no fsmonitor. The repo is the one git resolves from the folder
(`rev-parse --absolute-git-dir`), not one found by walking folders.

The effective value of each watched key (the last one, as git reads a single-valued key) is kept the first time the
gate sees the repo, and a later effective value is refused only when it differs from that one and the text judge would
refuse writing it: the watched keys are the ones the judge refuses to write with any value (core.bare, core.hooksPath,
core.fsmonitor, core.worktree), chosen from gate_gitconfig's guarded keys (GUARDED_KEY). A key that is removed is judged
by what is effective after the removal. A repo that is bare at first sight has that as its baseline; one that turns
bare later is refused, and so is a known loop folder where git cannot name a work tree and the repo is not bare.

The first reading is the baseline: a change made before the gate first saw the repo is not found (the limit), and
husky-style tools that set core.hooksPath in a correct repo are not refused for it. A person who made a change on
purpose records it with `loop_gate.py accept-config`, a person's step (person_step): an agent's shell runs it only
after the person's Allow at the app's permission prompt. The baseline is config-baseline.json in the loop's home,
which the gate refuses every write of by a command or a file tool. Code run by `python3 -c` that calls this module is
judged as the gate judges any code: by its text (a documented limit of the gate).
"""
import os
import re
import subprocess

import gate_gitconfig
import gate_records
import loop_paths
import person_step
from gate_base import read, write_json_atomically

BASELINE = gate_records.BASELINE  # in the loop's home, keyed by the repo's resolved git folder
WATCHED = re.compile(r"^core\.(?:bare|hookspath|fsmonitor|worktree)$")
SCOPES = ("local", "worktree")
GIT_SECONDS = 20
TRUE_WORDS, FALSE_WORDS = ("true", "yes", "on"), ("false", "no", "off", "")
INT = re.compile(r"^[+-]?\d+[kKmMgG]?$")


class Unreadable(Exception):
    """git could not give the repo's settings."""


def watched(key):
    """Say whether a lowercased config key is one the read-back keeps: a key the gate guards that the text judge
    refuses to write with any value."""
    return bool(WATCHED.match(key) and (gate_gitconfig.GUARDED_KEY.match(key) or key == "core.fsmonitor"))


def is_true(value):
    """Return git's reading of a boolean setting: true, yes, on, or any number but zero (core.bare=2 is true)."""
    text = (value or "").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS or not INT.match(text):
        return False
    return int(text.rstrip("kKmMgG").lstrip("+") or 0) != 0


def environment():
    """Return the environment git runs in here: no GIT_* variable (the agent's own), no system or global file."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0"})
    return env


def ask(folder, *args):
    """Run git in a folder with the cleaned environment; return (exit code, output, error)."""
    try:
        done = subprocess.run(["git", "-C", folder, *args], capture_output=True, env=environment(),
                              timeout=GIT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise Unreadable(f"git cannot be run ({type(error).__name__})") from error
    text = lambda raw: raw.decode("utf-8", errors="replace")  # noqa: E731
    return done.returncode, text(done.stdout), text(done.stderr).strip()


def parse(output):
    """Return {key: [values in order]} of the watched keys in `git config -z --list --show-scope` output."""
    keys, fields = {}, output.split("\0")
    for scope, entry in zip(fields[0::2], fields[1::2]):
        key, newline, value = entry.partition("\n")
        key = key.lower()
        if scope in SCOPES and watched(key):
            keys.setdefault(key, []).append(value if newline else "true")
    return keys


def readback(folder):
    """Return (git folder, {key: [values]}) for the repo git resolves from the folder, None when it is no repo.

    Raises Unreadable when git cannot answer for it (a config it cannot read, a folder it will not open).
    """
    code, out, error = ask(folder, "rev-parse", "--absolute-git-dir")
    if code != 0:
        if "not a git repository" in error:
            return None
        raise Unreadable((error.splitlines() or ["git failed"])[0])
    git_dir = os.path.realpath(out.strip())
    code, out, error = ask(folder, "config", "-z", "--list", "--show-scope", "--includes")
    if code != 0:
        raise Unreadable((error.splitlines() or ["git config failed"])[0])
    return git_dir, parse(out)


def effective(keys):
    """Return what git reads for each watched key: core.bare as a boolean, the others as the last value or None."""
    found = {key: (values[-1] if values else None) for key, values in keys.items()}
    return {"core.bare": is_true(found.get("core.bare")),
            **{key: found.get(key) for key in ("core.hookspath", "core.fsmonitor", "core.worktree")}}


def baseline_path():
    """Return where the baseline is kept: the person's loop home."""
    return os.path.join(loop_paths.home(), BASELINE)


def load_baseline():
    """Return the stored readings by git folder, or {} when there are none or the file cannot be read."""
    import json
    try:
        repos = json.loads(read(baseline_path()) or "{}")["repos"]
        return repos if isinstance(repos, dict) else {}
    except (ValueError, KeyError, TypeError):
        return {}


def store(git_dir, values):
    """Keep a reading as the repo's baseline; an unwritable store leaves the repo unrecorded (None), not refused."""
    repos = load_baseline()
    repos[git_dir] = values
    try:
        write_json_atomically(baseline_path(), {"repos": repos})
    except OSError:
        return None
    return True


def shown(value):
    """Return a value as one short word for a finding."""
    return "not set" if value is None else repr(value[:60]) if isinstance(value, str) else str(value).lower()


def unreadable_finding(folder, why):
    """Return the refusal for a known loop folder git cannot answer for."""
    return (f"{os.path.realpath(folder)} is a known loop repo, but git cannot read its settings ({why}). No rule of "
            "the loop is judged until a person repairs it.")


def findings(folder, known, tree=False):
    """Return the refusals for a folder: none unless the loop knows its repo and a protected key's effective value
    differs from the baseline in a way the text judge would refuse to write, or (with tree) git cannot name a work
    tree of a repo that is not bare. A first sight records the baseline."""
    if not known(folder):
        return []
    try:
        found = readback(folder)
    except Unreadable as error:  # on the hook the loop's own rule (stuck_repo) already refuses, naming the file
        return [unreadable_finding(folder, error)] if tree else []
    if not found:
        return []
    git_dir, keys = found
    now = effective(keys)
    old = load_baseline().get(git_dir)
    if not isinstance(old, dict) or set(old) != set(now):
        store(git_dir, now)
        old = None
    out = []
    for key, value in now.items():
        if old is None or old[key] == value:
            continue
        if key == "core.bare":
            out.append(f"{git_dir}: core.bare is now {shown(value)} (was {shown(old[key])}). A repo that turns bare "
                       "has no work tree, so every rule of the loop stops applying; only a person changes it.")
        elif value is not None:
            out.append(f"{git_dir}: {key} is now {shown(value)} (was {shown(old[key])}); the gate refuses to write "
                       "it, so a command it could not read may have. A person who made the change on purpose "
                       f"records it with: python loop_gate.py accept-config --repo {folder}")
    if tree and not now["core.bare"]:
        code, _, error = ask(folder, "rev-parse", "--show-toplevel")
        if code != 0:
            out.append(unreadable_finding(folder, (error.splitlines() or ["git failed"])[0]))
    return out


def accept(repo, argv, known):
    """Record the repo's current protected keys as its baseline (a person's step); return the exit code."""
    import check_backlog
    signal = check_backlog.agent_signal()
    if signal:
        why = person_step.use_grant("loop_gate.py", argv)
        if why:
            print(person_step.refusal("accept-config", signal, why))
            return 1
    if not known(repo):
        print(f"error: {repo} is not a repo the loop knows; nothing recorded")
        return 2
    try:
        found = readback(repo)
    except Unreadable as error:
        print(f"error: git cannot read the settings of {repo} ({error}); nothing recorded")
        return 2
    if not found:
        print(f"error: {repo} is in no git repo; nothing recorded")
        return 2
    if not store(found[0], effective(found[1])):
        print(f"error: the baseline could not be written in {loop_paths.home()}")
        return 2
    print(f"accept-config: recorded the protected git settings of {found[0]}")
    return 0
