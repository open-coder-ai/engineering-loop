"""The loop's one-line notices (git settings not passed, no file lock, what the next version takes out) and the stop
for no folder calls."""
import hashlib
import os
import sys
import tempfile
import time
import re

import interpreter
import loop_paths_below as below
from loop_paths_files import NotSet
from loop_paths_say import script

REPORTED = set()  # the names of the account's settings reported as not passed, once for the process
# the dropped settings worth a notice: they can change where a credential goes or which address a remote means
CREDENTIAL_ROUTE = re.compile(
    r"^(?:credential\.|url\.|https?\.[a-z]+://|https?\.(?:proxy|extraheader|sslverify|sslcainfo|cookiefile)$)",
    re.IGNORECASE)
NOTICE_HOURS = 6  # a notice already printed for this repo and these settings is not printed again for this long
NOT_PASSED = ("loop: the account's git setting {name} is not passed to git in the specs repo (a credential helper is "
              "passed by the name of a built-in one or as `gh auth git-credential`; url.*, http.* and the rest are not "
              "passed): use ssh or a built-in helper for the specs repo's remote.")

SESSION = "CLAUDE_CODE_SESSION_ID"
# what the next version takes out, each with what to do before it
GOING_OUT = {
    "layout": ("For the person: the loop's records of this project have the first record layout (`project/` or "
               "`001-name` folders), which the next version of the Engineering loop no longer reads. What to do: let "
               "what has begun finish with this version, then run `{migrate}`: it shows what would move, and moves it "
               "only with --apply."),
    "folder": ("For the person: this project is used without git (folder mode), which the next version of the "
               "Engineering loop no longer does. What to do: let what has begun finish with this version; after the "
               "update run `git init` in the folder, commit its files and set the loop up again."),
    "strict": ("For the person: this project's sessions run in strict mode (`Permissions: strict` in preflight.md), "
               "which the next version of the Engineering loop no longer has. What to do: let what has begun finish "
               "with this version; where nothing has begun, write `Permissions: auto` there and approve it again."),
}


def notice_stamp(*key):
    """Return the stamp file that says the notice for this key was printed lately (best effort)."""
    seen = hashlib.sha256("\0".join(key).encode("utf-8", "replace")).hexdigest()
    return os.path.join(tempfile.gettempdir(), f"engineering-loop-notice-{seen[:24]}")


def printed_lately(*key, hours=NOTICE_HOURS):
    """Say whether the notice for this key was printed in the last `hours`, and mark it printed if it was not.
    Each script and hook is its own process, so once per process is once per call: the stamp makes it once per run.
    Best effort: with no stamp the notice prints again, which is the safe side."""
    stamp = notice_stamp(*key)
    try:
        if time.time() - os.stat(stamp).st_mtime < hours * 3600:
            return True
    except OSError:
        pass
    try:
        with open(stamp, "w", encoding="utf-8") as handle:
            handle.write("printed\n")
    except OSError:
        pass
    return False


def report_dropped(top, dropped, remote):
    """Name on stderr, once per run and never with a value, each dropped setting that can change where a credential
    goes, and only for a specs repo that has a remote; an ordinary setting, or no remote, prints nothing."""
    names = [name for name in dict.fromkeys(dropped) if CREDENTIAL_ROUTE.match(name) and name.lower() not in REPORTED]
    if not names or not remote:
        return
    REPORTED.update(name.lower() for name in names)
    if not printed_lately("dropped", os.path.realpath(top), *sorted(names)):
        for name in names:
            print(NOT_PASSED.format(name=name), file=sys.stderr)


def going_out(paths, preflight=None, out=None):
    """Say in one line, once a session, each way this project uses that the next version takes out. `preflight` is the
    text of preflight.md, where one is run. An item session is told nothing (no person reads it), and neither is a dry
    run: its sandbox is not the person's project."""
    ways = ["folder"] if paths.get("folder_mode") else ["layout"] if paths.get("layout") == 1 else []
    if preflight:
        from project_run_text import field  # here: it imports loop_paths, which imports this module
        ways += ["strict"] if (field(preflight, "Permissions") or "").strip("[]` ").lower() == "strict" else []
    if not ways:
        return
    import dry_run_agent  # here, both: a project that uses none of them does not need them
    import gate_unread
    session, top = os.environ.get(SESSION, ""), os.path.realpath(paths["production"])
    if gate_unread.item_session() or os.path.exists(os.path.join(os.path.dirname(top), dry_run_agent.MARKER)):
        return
    for way in ways:
        if not printed_lately("going out", way, top, session, hours=float("inf") if session else NOTICE_HOURS):
            migrate = interpreter.script_command(script("loop_migrate.py"), "--repo", interpreter.path_word(top))
            print(GOING_OUT[way].format(migrate=migrate), file=out or sys.stderr)


def going_out_at(locate, args):
    """Do so before the commands of loop_paths.py a run or a stage begins with; what is wrong with the project is said
    by the command itself."""
    if args.command not in ("show", "folder-check", "reserve"):
        return
    try:
        paths = locate(args.folder if args.command == "folder-check" else args.repo, owners=False)
    except (NotSet, OSError, ValueError):
        return
    going_out(paths)


def need_dir_fd():
    """Stop with one line where this system can open names below an open folder neither by descriptor (dir_fd) nor by
    Windows handle: the snapshot reads and writes the specs repo that way, so no git runs in it there."""
    if not below.supported():
        raise NotSet("the specs repo's snapshot opens names below an open folder, which this system cannot do (it has "
                     "neither dir_fd nor the Windows file calls): run the loop on Linux, macOS, Windows or WSL; no git "
                     "runs in the specs repo here.")
