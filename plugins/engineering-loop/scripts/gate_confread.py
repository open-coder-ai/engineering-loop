"""The read-back of a loop repo's protected git settings: what the text judge cannot see, read as git reads it.

The gate judges command text. A command whose text it cannot resolve (a script fed to a shell, an alias, a run-time
assembly) can still set core.bare, core.hooksPath, core.fsmonitor or a key that names a program git runs. This module
asks git for the repo's own settings (`git rev-parse --absolute-git-dir`, then
`git config -z --list --show-scope --includes`, local
and worktree scopes only, so git's own parser reads BOMs, comments, continuation lines and `~` in an include as it will
when it runs), with every GIT_* variable dropped from the environment, so GIT_DIR and GIT_CONFIG_* cannot point it
elsewhere or hide a file. HOME stays: git expands `~` from it and will again. `git config` runs no hook and no
fsmonitor.
The repo is the one git resolves from the folder.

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
import contextlib
import glob
import hashlib
import json
import os
import re
import stat
import subprocess
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

import gate_commands
import gate_gitconfig
import gate_records
import gate_trust
import loop_paths
import person_step
from gate_base import CannotCheck, read, write_json_atomically

BASELINE = gate_records.BASELINE  # in the loop's home, keyed by the repo's resolved git folder
SCOPES = ("local", "worktree")
GIT_SECONDS = 20
TRUE_WORDS, FALSE_WORDS = ("true", "yes", "on"), ("false", "no", "off", "")
INT = re.compile(r"^[+-]?\d+[kKmMgG]?$")
BARE = "core.bare"
# Keys the judge refuses to write that a correct ordinary tool writes, found by running the tools
# (tests/test_gate_confread): extensions.* (git sparse-checkout init, git worktree), remote.*.push/mirror (git remote
# add --mirror), push.default, branch.*.remote/pushRemote (git push -u, git branch --set-upstream-to) and
# safe.directory (git ignores it in a repo's own config); each is a documented limit of the read-back, and is still
# refused as command text.
DROPPED = re.compile(r"^(?:extensions\..+|remote\..+\.(?:push|mirror)|push\.default|branch\..+\.(?:pushremote|remote)|"
                     r"safe\.directory)$", re.IGNORECASE)
# filter.<driver>.clean/smudge/process runs code on git add and checkout, so it is kept, except the exact values that
# `git lfs install --local` writes (read from git-lfs 3.4.1, with and without --skip-smudge).
LFS_FILTER = {"filter.lfs.clean": ("git-lfs clean -- %f",),
              "filter.lfs.smudge": ("git-lfs smudge -- %f", "git-lfs smudge --skip -- %f"),
              "filter.lfs.process": ("git-lfs filter-process", "git-lfs filter-process --skip")}
# W3-51b adds code_setting (a submodule update command); it is picked up when it is there.
CODE_SETTING = getattr(gate_gitconfig, "code_setting", None)
INCLUDE_KEY = gate_gitconfig.INCLUDE_KEY
JUDGE_KEYS = (gate_gitconfig.BARE_KEY, gate_gitconfig.GUARDED_KEY, gate_gitconfig.INCLUDE_KEY, gate_trust.IDENTITY_KEY,
              gate_trust.RUNS_KEY)


class Unreadable(Exception):
    """git could not give the repo's settings; hard when git itself timed out or could not be run."""

    def __init__(self, why, hard=False):
        super().__init__(why)
        self.hard = hard


def watched(key, value=None):
    """Say whether a lowercased config key (with its value) is one the read-back keeps: one the text judge refuses to
    write, from the judge's own patterns, less DROPPED."""
    if DROPPED.match(key) or value is not None and value.strip() in LFS_FILTER.get(key, ()):
        return False
    return (any(pattern.match(key) for pattern in JUDGE_KEYS) or bool(gate_commands.runs(key, value))
            or bool(CODE_SETTING and CODE_SETTING(key, value)))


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
    if code != 0 and ("path-format" in error or code == 129):  # git before 2.31: no such option; resolve it here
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


def baseline_path():
    """Return where the baseline is kept: the person's loop home."""
    return os.path.join(loop_paths.home(), BASELINE)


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


def marker_path(git_dir):
    """Return the file that says the gate has read this repo's settings: a second record, in a folder of its own, so
    deleting the baseline file alone does not make the repo a first sight again."""
    name = hashlib.sha256(git_dir.encode("utf-8")).hexdigest()[:32]
    return os.path.join(loop_paths.home(), gate_records.SEEN_DIR, name)


def seen_state(git_dir):
    """Return "unseen" only when the marker is clean absent (ENOENT); "seen" when it is there; "unknown" for any other
    answer (a folder that cannot be searched, a file where a folder should be): the repo may have been read."""
    try:
        os.lstat(marker_path(git_dir))
    except FileNotFoundError:
        return "unseen"
    except OSError:
        return "unknown"
    return "seen"


# never follow a link, never block on a pipe (each where the system has the flag)
OPEN_SAFELY = (os.O_NOFOLLOW if hasattr(os, "O_NOFOLLOW") else 0) | (os.O_NONBLOCK if hasattr(os, "O_NONBLOCK") else 0)
LOCK_TRIES, LOCK_WAIT = 250, 0.02  # about 5 seconds of waiting for another process that is writing a reading


class StoreFailed(Exception):
    """A reading could not be recorded: path is what stopped it, why says how, fix says who clears it."""

    def __init__(self, path, why, fix):
        super().__init__(f"{path} {why}")
        self.path, self.why, self.fix = path, why, fix


def lock_taken(descriptor):
    """Try to take an exclusive lock on an open file without waiting; say whether it was taken."""
    try:
        if fcntl is not None:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif msvcrt is not None:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def locked():
    """Hold the baseline's lock while one reading is added: two processes that first see two repos at once must not
    each write the whole record from what they read, or one entry is lost (and its repo then looks read-but-gone).

    The lock is the operating system's lock on a plain file that stays where it is: it is released when its holder
    ends or dies, so there is no stale lock to take over and nothing is ever moved aside or removed. A file that is not
    a plain file (a folder, a pipe, a link) is never opened; a lock held by another process past about 5 seconds is
    waited for, then refused. Raises StoreFailed, naming the path and who clears it, when the lock cannot be held."""
    path = baseline_path() + ".lock"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError as error:
        raise StoreFailed(os.path.dirname(path), "cannot be made", "a person makes the loop home writable, then reruns "
                          "the command") from error
    for leaked in glob.glob(glob.escape(path) + ".stale.*"):  # left by an earlier version of the lock
        with contextlib.suppress(OSError):
            if stat.S_ISREG(os.lstat(leaked).st_mode):
                os.remove(leaked)
    flags = os.O_RDWR | os.O_CREAT | OPEN_SAFELY
    descriptor = None
    for _ in range(LOCK_TRIES):
        try:
            seen = os.lstat(path)
        except FileNotFoundError:
            seen = None
        except OSError as error:
            raise StoreFailed(path, "cannot be read", "a person removes it, then reruns the command") from error
        if seen is not None and not stat.S_ISREG(seen.st_mode):
            raise StoreFailed(path, "is not a plain file", "a person removes it, then reruns the command")
        try:
            descriptor = os.open(path, flags, 0o600)
        except OSError as error:
            raise StoreFailed(path, "cannot be opened", "a person removes it or makes it writable, then reruns the "
                              "command") from error
        held = os.fstat(descriptor)
        if stat.S_ISREG(held.st_mode) and lock_taken(descriptor):
            try:
                now = os.lstat(path)
            except FileNotFoundError:
                now = None
            if now is not None and (now.st_dev, now.st_ino) == (held.st_dev, held.st_ino):
                break  # the file that was locked is the one at the path
        os.close(descriptor)
        descriptor = None
        time.sleep(LOCK_WAIT)
    if descriptor is None:
        raise StoreFailed(path, "is held by another process", "wait a moment, then rerun the command")
    try:
        yield path
    finally:
        os.close(descriptor)  # the system releases the lock; the file stays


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
                          "accept-config (loop_gate.py accept-config --repo <the repo>)")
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
                                f"checked them runs `python loop_gate.py accept-config --repo {folder}`"]
                    record(git_dir, now)  # the lock is held once, for the read and the write
                    return []
        except StoreFailed as error:  # a first sight that cannot be recorded is not one that can be passed
            raise CannotCheck(f"cannot check {git_dir}: {error}; {error.fix}") from error
    out = [f"{git_dir}: {what} changed from {shown(before)} to {shown(after)}; a person who made the change "
           f"runs `python loop_gate.py accept-config --repo {folder}`" for what, before, after in changes(old, now)]
    if tree and not now["bare"]:
        code, _, error = ask(folder, "rev-parse", "--show-toplevel")
        if code != 0:
            out.append(unreadable_finding(folder, (error.splitlines() or ["git failed"])[0]))
    return out


def unsettled(state, old, now):
    """Return whether the baseline holds no usable reading of this repo to compare the new one with."""
    return state == "unreadable" or not isinstance(old, dict) or set(old) != set(now)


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
