"""The loop's git hook files and the record of hook runs."""
import datetime
import gate_seen
import gate_unread
from gate_hooks_lock import break_stale_lock, holder_gone, lock_holder, not_a_file, open_lock  # noqa: F401
from loop_paths_lock import RELEASE_TRIES, remove_lock  # noqa: F401
import json
import loop_paths
import os
import re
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
            if holder and holder_gone(holder) and break_stale_lock(lock, dead=holder) and lock_holder(lock) != holder:
                continue  # a lock that could not be moved waits its turn below, under the two time limits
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
            release(lock, owner)
    except OSError:
        return


def release(lock, owner):
    """Remove this call's own lock, if it still holds it (remove_lock tries again where Windows refuses)."""
    try:
        with open_lock(lock) as held:
            mine = held.read() == owner
        if mine:
            remove_lock(lock)
    except (OSError, ValueError):
        pass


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
  # an update moves the plugin: look for its present place, in the same cache and in this account's
  AT=$(printf '%s' "$GATE" | tr '\\\\' '/')
  ROOT=${AT%/scripts/*}
  CONFIG=$(printf '%s' "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" | tr '\\\\' '/')
  BESIDE=/nonexistent
  case "$ROOT" in */plugins/cache/*/*/*) BESIDE=${ROOT%/*};; esac
  FOUND=
  for C in "$BESIDE"/*/scripts/loop_gate.py "$CONFIG"/plugins/cache/*/engineering-loop/*/scripts/loop_gate.py; do
    [ -f "$C" ] && [ ! -e "${C%/scripts/*}/.orphaned_at" ] || continue
    if [ -z "$FOUND" ] || [ "$C" -nt "$FOUND" ]; then FOUND=$C; fi
  done
  SEEN=$AT
  while [ ! -e "$SEEN" ]; do case "$SEEN" in */*) SEEN=${SEEN%/*};; *) break;; esac; done
  if [ -n "$FOUND" ]; then
    GATE=$FOUND
  elif [ -e "$AT" ] || [ -e "$ROOT/.claude-plugin/plugin.json" ] || { [ -d "$SEEN" ] && [ ! -x "$SEEN" ]; }; then
    echo "engineering-loop: $GATE cannot be run: the plugin is there, its guard is not" >&2
    echo "engineering-loop: run loop_gate.py git-hooks install again from the plugin's current folder" >&2
    if on_loop_branch || on_project_branch; then exit 1; fi
    exit 0
  else
    case "$0" in *commit-msg) grep -qsF "__MARK__" "${0%commit-msg}pre-commit" 2>&1 && exit 0;; esac
    echo "engineering-loop: the guard is gone (plugin removed or moved), so nothing was checked; to remove the" \\
      "loop's hooks, delete pre-commit, commit-msg, pre-merge-commit and pre-push in ${0%/*}" >&2
    exit 0
  fi
fi
for PY in python3 python py; do
  ARG=
  [ "$PY" = py ] && ARG=-3
  if command -v "$PY" >/dev/null 2>&1 && "$PY" $ARG -c "" >/dev/null 2>&1; then
    OUT=$("$PY" $ARG "$GATE" __ARGS__ 2>&1)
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
