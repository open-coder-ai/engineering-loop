"""The loop's one-line notices (git settings not passed, no file lock) and the dir_fd stop, kept out of loop_paths."""
import hashlib
import os
import sys
import tempfile
import time
import re

from loop_paths_files import NotSet

OPEN = os.open  # as imported: a caller that wraps os.open does not change what the system supports
REPORTED = set()  # the names of the account's settings reported as not passed, once for the process
# the dropped settings worth a notice: they can change where a credential goes or which address a remote means
CREDENTIAL_ROUTE = re.compile(
    r"^(?:credential\.|url\.|https?\.[a-z]+://|https?\.(?:proxy|extraheader|sslverify|sslcainfo|cookiefile)$)",
    re.IGNORECASE)
NOTICE_HOURS = 6  # a notice already printed for this repo and these settings is not printed again for this long
NOT_PASSED = ("loop: the account's git setting {name} is not passed to git in the specs repo (a credential helper is "
              "passed by the name of a built-in one or as `gh auth git-credential`; url.*, http.* and the rest are not "
              "passed): use ssh or a built-in helper for the specs repo's remote.")


def notice_stamp(*key):
    """Return the stamp file that says the notice for this key was printed lately (best effort)."""
    seen = hashlib.sha256("\0".join(key).encode("utf-8", "replace")).hexdigest()
    return os.path.join(tempfile.gettempdir(), f"engineering-loop-notice-{seen[:24]}")


def printed_lately(*key):
    """Say whether the notice for this key was printed in the last NOTICE_HOURS, and mark it printed if it was not.
    Each script and hook is its own process, so once per process is once per call: the stamp makes it once per run.
    Best effort: with no stamp the notice prints again, which is the safe side."""
    stamp = notice_stamp(*key)
    try:
        if time.time() - os.stat(stamp).st_mtime < NOTICE_HOURS * 3600:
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


def need_dir_fd():
    """Stop with one line where this Python cannot open a name below an open folder (Windows): the snapshot reads and
    writes the specs repo that way, so no git runs in it there, instead of a bare NotImplementedError."""
    if OPEN not in os.supports_dir_fd:
        raise NotSet("the specs repo's snapshot opens names below an open folder, which this system cannot do "
                     "(Windows): run the loop on Linux, macOS or WSL; no git runs in the specs repo here.")
