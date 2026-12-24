"""The read-back of a loop repo's protected git settings: what the text judge cannot see, read as git reads it.

The gate judges command text. A command whose text it cannot resolve (a script fed to a shell, an alias, a run-time
assembly) can still set core.bare, core.hooksPath, core.fsmonitor or a key that names a program git runs. This module
asks git for the repo's own settings (`git rev-parse --git-common-dir`, then `git config -z --list --show-scope
--includes`, local and worktree scopes only, so git's own parser reads BOMs, comments, continuation lines and `~` in an
include as it will when it runs), with every GIT_* variable dropped from the environment, so GIT_DIR and GIT_CONFIG_*
cannot point it elsewhere or hide a file. HOME stays: git expands `~` from it and will again. `git config` runs no hook
and no fsmonitor. The repo is the one git resolves from the folder.

Kept at first sight, per repo: the values of each watched key, core.bare as git's boolean, and every include directive
(include.path and includeIf.*.path, which a branch or folder condition can switch on later, so the effective values at
one moment do not show them). A later reading is refused when a watched key has a new effective (last) value or a value
that was not there, when core.bare turned true, or when an include directive was added or changed. A removed value
is judged by what is effective after the removal.

A key is watched when the text judge refuses to write it (the judge's own patterns: gate_gitconfig BARE_KEY,
GUARDED_KEY and INCLUDE_KEY, gate_trust IDENTITY_KEY and RUNS_KEY, gate_commands.runs for a value that names a
command), less the keys a correct ordinary tool writes (DROPPED, each with the tool). The first reading is the
baseline: a change made before the gate first saw the repo is not found, and a tool such as husky that sets
core.hooksPath in a correct repo is not refused for it. A person who made a change on purpose records it with
`loop_gate.py accept-config`, a person's step (person_step). The baseline is config-baseline.json in the loop's
home, which the gate refuses every write of by a command or a file tool. Code run by `python3 -c` that builds the path
at run time, or calls this module, is judged as the gate judges any code, by its text: a documented limit. So is a
command that sets a key, runs a git command that uses it and unsets it again within one command the text judge cannot
resolve: the read-back sees the state before and after a command, not between.
"""
import json
import os
import subprocess

import gate_gitconfig  # noqa: F401  (read through this module by tests/test_gate_confread)
import gate_once
import gate_trust  # noqa: F401
import interpreter
import person_step
from gate_base import CannotCheck, read, write_json_atomically
from gate_confread_keys import BARE, BASELINE, GIT_SECONDS, INCLUDE_KEY, JUDGE_KEYS, SCOPES, is_true, watched
from gate_confread_lock import StoreFailed, baseline_path, lock_taken, locked
from gate_confread_read import (
    accept_command,
    Unreadable, accept_advice, changes, environment, marker_path, shown, unreadable_finding, unsettled,
)


def pending(folder):
    """Return the lines the prompt of accept-config shows: each watched setting that would be recorded as it is now,
    with what the baseline has, or a note when there is no baseline; never raises."""
    try:
        found = readback(folder)
        if not found:
            return ["no git repo here; nothing would be recorded"]
        git_dir, now = found
        old = load_baseline()[0].get(git_dir)
        if old is None:
            keys = {**now["keys"], **{"include": now["includes"]}, "core.bare": [str(now["bare"]).lower()]}
            return [f"{git_dir}: no baseline yet; it would record " + "; ".join(
                f"{key}={shown(value)}" for key, value in sorted(keys.items()) if value) + "."]
        return [f"{what}: {shown(before)} -> {shown(after)}" for what, before, after in changes(old, now)] or [
            f"{git_dir}: no watched setting differs from the baseline; it would record it again unchanged"]
    except (Unreadable, OSError, ValueError, KeyError, TypeError) as error:
        return [f"the settings could not be read now ({type(error).__name__}); read them with git config --list "
                "first"]


@gate_once.asked_once
def ask(folder, *args):
    """Run git in a folder with the cleaned environment; return (exit code, output, error)."""
    try:
        done = subprocess.run(argv := ["git", "-C", folder, *args], executable=interpreter.started(argv),
                              capture_output=True, env=environment(), timeout=GIT_SECONDS, check=False)
    except subprocess.TimeoutExpired as error:
        raise Unreadable("git timed out", hard=True) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise Unreadable(f"git cannot be run ({type(error).__name__})", hard=True) from error
    text = lambda raw: raw.decode("utf-8", errors="replace")  # noqa: E731
    return done.returncode, text(done.stdout), text(done.stderr).strip()


def readback(folder):
    """Return (common git folder, reading) for the repo git resolves from the folder, None when it is no repo.

    The reading is {"keys": {key: [values]}, "includes": [key=value], "bare": boolean}, from the local and worktree
    scopes. Raises Unreadable when git cannot answer for the repo (a config it cannot read, a folder it will not open).
    """
    code, out, error = ask(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0 and ("path-format" in error or code == 129) or out.startswith("--"):  # git before 2.31 (may echo it)
        code, out, error = ask(folder, "rev-parse", "--git-common-dir")
        if code == 0:  # a relative answer is relative to the folder git ran in
            out = os.path.join(os.path.realpath(folder), out.strip())
    if code != 0:
        if "not a git repository" in error:
            return None
        raise Unreadable((error.splitlines() or ["git failed"])[0])
    git_dir = os.path.realpath(out.strip())  # the folder the config is shared in, so every worktree of a repo is one
    code, out, error = ask(folder, "config", "-z", "--list", "--show-scope", "--includes")
    if code != 0:
        raise Unreadable((error.splitlines() or ["git config failed"])[0])
    fields = out.split("\0")
    keys, includes, bare = {}, [], None
    for scope, entry in zip(fields[0::2], fields[1::2]):
        if scope not in SCOPES:
            continue
        key, newline, value = entry.partition("\n")
        key, value = key.lower(), value if newline else "true"
        if key == BARE:
            bare = value
        elif INCLUDE_KEY.match(key):
            includes.append(f"{key}={value}")
        if watched(key, value) and not INCLUDE_KEY.match(key):
            keys.setdefault(key, []).append(value)
    return git_dir, {"keys": keys, "includes": sorted(set(includes)), "bare": is_true(bare)}


def load_baseline():
    """Return (readings by git folder, state): "ok", "missing" (the file does not exist: a clean ENOENT) or
    "unreadable" (any other error, or text that is not the record); the readings are {} unless ok."""
    try:
        with open(baseline_path(), encoding="utf-8") as handle:
            repos = json.load(handle)["repos"]
    except FileNotFoundError:
        return {}, "missing"
    except (OSError, ValueError, KeyError, TypeError):
        return {}, "unreadable"
    return (repos, "ok") if isinstance(repos, dict) else ({}, "unreadable")


def seen_state(git_dir):
    """Return "unseen" only when the marker is clean absent (ENOENT); "seen" when it is there; "unknown" for any other
    answer (a folder that cannot be searched, a file where a folder should be): the repo may have been read."""
    try:
        os.lstat(marker_path(git_dir))
    except FileNotFoundError:
        return "unseen" if absent_folder_below_a_folder(marker_path(git_dir)) else "unknown"
    except OSError:
        return "unknown"
    return "seen"


def absent_folder_below_a_folder(path):
    """Say whether the nearest part of a path that exists is a folder: Windows answers "not found" for a path under a
    file, where Linux answers "not a directory", and a file where a folder should be is not an unseen repo."""
    while not os.path.lexists(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return os.path.isdir(path)


def store(git_dir, reading, replace=False):
    """Mark the repo as seen, then keep its reading as the baseline. Raise StoreFailed, naming the file or folder that
    stopped it and who clears it, when it cannot. The marker goes first: a failure after it leaves a repo that is seen
    with no baseline, which is refused, never one that is unseen with a baseline. An unreadable baseline file is
    replaced only by a person's accept-config (replace)."""
    with locked():
        record(git_dir, reading, replace)
    return True


def record(git_dir, reading, replace=False):
    """Do store's work; the caller holds the baseline's lock (locked)."""
    repos, state = load_baseline()
    if state == "unreadable" and not replace:
        raise StoreFailed(baseline_path(), "cannot be read", "a person who has checked the repo's settings runs "
                          f"accept-config ({accept_command('<the repo>')})")
    repos[git_dir] = reading
    folder = os.path.dirname(marker_path(git_dir))
    try:
        os.makedirs(folder, exist_ok=True)
        with open(marker_path(git_dir), "w", encoding="utf-8") as handle:
            handle.write(git_dir + "\n")
    except OSError as error:
        raise StoreFailed(folder, "cannot be written", "a person makes the folder writable, then reruns the "
                          "command") from error
    try:
        write_json_atomically(baseline_path(), {"repos": repos})
    except OSError as error:
        raise StoreFailed(baseline_path(), "cannot be written", "a person makes the loop home writable, then "
                          "reruns the command") from error


def findings(folder, known, tree=False):
    """Return the refusals for a folder: none unless the loop knows its repo and its protected settings differ from
    the baseline (changes), or git cannot read them in a way the hook's own rules do not already refuse, or (with tree)
    git cannot name a work tree of a repo that is not bare. A first sight records the baseline."""
    if not known(folder):
        return []
    try:
        found = readback(folder)
    except Unreadable as error:
        # A repo git cannot read is a known loop repo the hook refuses git in already (stuck_repo, naming the file);
        # a git that timed out or cannot be run is refused here, as the hook refuses on its own timeouts.
        return [unreadable_finding(folder, error)] if tree or error.hard else []
    if not found:
        return [unreadable_finding(folder, "git finds no repo there")] if tree else []
    git_dir, now = found
    repos, state = load_baseline()
    old = repos.get(git_dir)
    if unsettled(state, old, now):
        # A first sight writes its marker, then its baseline, under the lock; the read above took none, so it may have
        # fallen between the two. The baseline and the marker are read again together under the lock, and the choice
        # between a first sight and a refusal is made from that one reading. A baseline that is gone or unreadable, or a
        # marker that cannot be checked, is a repo that may have been read: refused, never re-recorded.
        try:
            with locked():
                repos, state = load_baseline()
                old = repos.get(git_dir)
                if unsettled(state, old, now):
                    if state == "unreadable" or seen_state(git_dir) != "unseen":
                        return [f"{git_dir}: the gate has read this repo's protected settings before, or cannot tell, "
                                f"and its baseline {baseline_path()} is missing or unreadable; a person who has "
                                f"checked them: {accept_advice(folder)}"]
                    record(git_dir, now)  # the lock is held once, for the read and the write
                    return []
        except StoreFailed as error:  # a first sight that cannot be recorded is not one that can be passed
            raise CannotCheck(f"cannot check {git_dir}: {error}; {error.fix}") from error
    out = [f"{git_dir}: {what} changed from {shown(before)} to {shown(after)}; "
           f"{accept_advice(folder)}" for what, before, after in changes(old, now)]
    if tree and not now["bare"]:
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
    try:
        store(*found, replace=True)
    except StoreFailed as error:
        print(f"error: the baseline could not be recorded: {error}; {error.fix}")
        return 2
    print(f"accept-config: recorded the protected git settings of {found[0]}")
    return 0
