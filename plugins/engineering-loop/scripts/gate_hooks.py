"""The loop's git hook files and the record of hook runs."""
import datetime
import glob
import gate_seen
import gate_unread
import json
import loop_paths
import os
import re
import stat
import sys
import time
from gate_base import CLOCK, CannotCheck, HOOK_SECONDS, git, loop_branch, read, write_json_atomically


HOOK_MARK = "# engineering-loop git hook: written by loop_gate.py git-hooks install"


HOOK_VERSION_LINE = re.compile(r"^# engineering-loop git hook version: (\S+)$", re.MULTILINE)


HOOK_BUDGET = HOOK_SECONDS - 20


def mark_hook_seen(repo, session=None, denied=None):
    """Note in the person's own folder that the gate ran as a hook for this production repo, and how often its
    environment had the item-session mark and the specs repo (hook_environment); never under .run/.

    hook_event_judged calls it once for every tool call the hook matcher sends whose input it can read, before the
    call is judged. Each count is read and rewritten under hook-seen.json.lock, so calls made at the same time each
    count once. A call waits while the lock changes hands, however long the queue of calls before it: a queue is not a
    stuck lock. A lock older than 30 seconds is taken over (break_stale_lock); a call is not counted, and says so
    on stderr, when one holder keeps the lock 10 seconds (a lock not yet written or just gone is no holder), or once
    it has used a quarter of the hook's time (10 of 40 seconds), which is
    kept to judge the call. The same counts are kept for the hook input's session_id (gate_seen), beside the totals.

    With denied (a list of rule ids, from gate_seen.rule_ids), the call was refused: a count is added for each id to
    the session's refusals, by rule id and nothing else (no command, path or argument), and no call is counted again.
    """
    try:
        root = loop_paths.production_root(repo)
        if root is None or loop_branch(repo) is None:
            return
        seen_now = hook_environment(root)
        path = os.path.join(loop_paths.home(), "hook-seen.json")
        lock, owner = path + ".lock", f"{os.getpid()}:{os.urandom(16).hex()}"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        last_holder, changed = None, time.monotonic()
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except OSError as error:
                if not loop_paths.lock_busy(error):
                    return
                if denied is not None:
                    return  # a count is not worth a slow refusal: the lock is busy, so it is not counted
            if not_a_file(lock):  # a folder or a link where the lock goes: no call holds that
                break_stale_lock(lock)
                print("engineering loop: hook call not counted in hook-seen.json: its lock is not a file",
                      file=sys.stderr)
                return
            holder = lock_holder(lock)
            if holder and holder_gone(holder) and break_stale_lock(lock, dead=holder):
                continue
            now = time.monotonic()
            if holder != last_holder or not holder:
                last_holder, changed = holder, now
            if now - changed > 10 or now > (CLOCK["deadline"] or float("inf")) - HOOK_BUDGET * 3 / 4:
                print("engineering loop: hook call not counted in hook-seen.json: "
                      + ("the hook's time is needed to judge the call" if now - changed <= 10 else
                         "one holder has kept its lock 10 seconds"), file=sys.stderr)
                return
            if not break_stale_lock(lock):
                print("engineering loop: hook call not counted in hook-seen.json: a lock could not be put back",
                      file=sys.stderr)
                return
            time.sleep(0.02)
        try:
            os.write(handle, owner.encode("ascii"))
        finally:
            os.close(handle)
        try:
            try:
                seen = json.loads(read(path) or "{}")
                repos = dict(seen["repos"])
            except (ValueError, KeyError, TypeError):
                repos = {}
            try:
                calls = int(repos[root]["calls"])
            except (KeyError, ValueError, TypeError):
                calls = 0
            if denied is not None:
                sessions = gate_seen.denied(repos.get(root), session, denied)
                if sessions and root in repos:
                    repos[root] = {**repos[root], "sessions": sessions}
                    write_json_atomically(path, {"repos": repos})
                return
            now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            entry = {"seen": now, "calls": calls + 1}
            for name, value in seen_now.items():
                try:
                    counts = {answer: int(repos[root][name][answer]) for answer in ("yes", "no")}
                except (KeyError, ValueError, TypeError):
                    counts = {"yes": 0, "no": 0}
                counts[value] += 1
                entry[name] = counts
            sessions = gate_seen.by_session(repos.get(root), session, seen_now)
            if sessions:
                entry["sessions"] = sessions
            repos[root] = entry
            write_json_atomically(path, {"repos": repos})
        finally:
            try:
                with open(lock, encoding="ascii") as held:
                    mine = held.read() == owner
                if mine:
                    os.remove(lock)
            except (OSError, ValueError):
                pass
    except OSError:
        return


def not_a_file(path):
    """Say whether something other than a regular file is at the path (one look, so a lock taken or put back as it is
    read is no answer: it is gone, or a file)."""
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def holder_gone(holder):
    """Say whether the call that wrote a lock (its text starts with the process number, a colon) is a process that no
    longer exists. Only where a signal 0 is a question (POSIX): elsewhere, and for any text without a number, no."""
    pid = holder.partition(":")[0] if ":" in holder else ""
    if os.name != "posix" or not pid.isdigit() or int(pid) in (0, os.getpid()):
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError, ValueError):
        return False  # alive, or not ours to ask about
    return False


def break_stale_lock(lock, dead=None):
    """Take a lock older than 30 seconds out of the way; return False when a newer lock could not be put back.

    With dead (the text of a lock whose process is gone), age does not matter: the lock is removed when it still holds
    that text, and linked back when another call took it since.

    The lock is renamed first, so one waiter wins, and its age is judged on the file it has: a lock taken since the
    waiter looked is linked back. Known limit: between the rename and the link the path is free, so a third call can
    take it and two calls hold the lock at once (a count can be lost); closing that takes an operating system lock.
    The same limit covers a breaker that stalls over 30 seconds there: the sweep can then remove the displaced lock.
    A stale file left by a call that stopped mid-break is removed once it is 30 seconds old."""
    try:
        for name in glob.glob(glob.escape(lock) + ".*.stale"):
            try:
                if time.time() - os.stat(name).st_mtime > 30:
                    os.remove(name)
            except OSError:
                pass
        if dead is None and time.time() - os.stat(lock).st_mtime <= 30:
            return True
        taken = f"{lock}.{os.urandom(8).hex()}.stale"
        os.rename(lock, taken)
    except OSError:
        return True
    try:
        if time.time() - os.stat(taken).st_mtime > 30 or dead is not None and lock_holder(taken) == dead:
            (os.rmdir if os.path.isdir(taken) and not os.path.islink(taken) else os.remove)(taken)
            return True
        os.link(taken, lock)
    except FileExistsError:
        pass
    except OSError:
        return not os.path.exists(taken)
    try:
        os.remove(taken)
    except OSError:
        pass
    return True


def lock_holder(lock):
    """Return the owner a lock file names, '' while its taker has not written it yet, or None when there is none."""
    try:
        with open(lock, encoding="ascii", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def hook_environment(root):
    """Return, as yes or no and never a path, whether this hook call has the driver's item-session mark, and whether
    ENGINEERING_LOOP_SPECS names a specs repo whose folder for this production root exists and is this root's."""
    try:
        specs = os.environ.get(loop_paths.ENV_SPECS)
        found = os.path.isdir(loop_paths.locate(root, specs=specs, owners=True)["folder"]) if specs else False
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        found = False
    return {"item_session": "yes" if gate_unread.item_session() else "no", "specs": "yes" if found else "no"}


HOOK_SCRIPT = """#!/bin/sh
__MARK__
# engineering-loop git hook version: __VERSION__
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR
GATE=__GATE__
on_loop_branch() {
  case "$(git symbolic-ref --quiet HEAD 2>&1)" in refs/heads/loop/*) return 0;; esac
  return 1
}
on_project_branch() {
  case "$(git symbolic-ref --quiet HEAD 2>&1)" in refs/heads/project/*) return 0;; esac
  return 1
}
if [ ! -f "$GATE" ]; then
  echo "engineering-loop: $GATE is missing; run loop_gate.py git-hooks install again" >&2
  exit 0
fi
for PY in python3 python; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "" >/dev/null 2>&1; then
    OUT=$("$PY" "$GATE" __ARGS__ 2>&1)
    CODE=$?
    [ "$CODE" -eq 0 ] || printf '%s\\n' "$OUT" >&2
    exit "$CODE"
  fi
done
echo "engineering-loop: no python on PATH; the loop's git hook did not run" >&2
if on_loop_branch || on_project_branch; then exit 1; fi
exit 0
"""


HOOK_CHECKS = {"pre-commit": "check commit --before-message --git-hook",
               "commit-msg": 'check commit --message-file "$1" --git-hook',
               "pre-push": "check push --git-hook", "pre-merge-commit": "check commit --git-hook"}


HOOKS_LIMIT = ("These hooks are defence in depth, not a guarantee: git commit --no-verify skips them, and anyone "
               "who can write files can delete or edit them, or set another hooks path.")


def hooks_folder(repo):
    """Return this clone's own hooks folder; stop when core.hooksPath points somewhere else."""
    configured = (git(repo, "config", "--get", "core.hooksPath", check=False) or "").strip()
    if configured:
        raise CannotCheck(f"core.hooksPath is set to {configured}; add 'check commit', 'check commit --message-file' "
                          "and 'check push' of this script to the hooks there yourself")
    path = git(repo, "rev-parse", "--git-path", "hooks").strip()
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(repo, path))


def hook_state(path):
    """Return 'ours' for a hook this script wrote, 'foreign' for any other hook, 'absent' for none."""
    text = read(path)
    if text is None:
        return "absent"
    return "ours" if HOOK_MARK in text else "foreign"


def hook_version(text):
    """Return the version an installed hook's text states, or None when it states none (a hook of version 1)."""
    found = HOOK_VERSION_LINE.search(text or "")
    return found.group(1) if found else None
