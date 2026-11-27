"""Shared by the guard scan tests: made-up values (assembled at run time), file builders and the pack index."""
import sys

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import guard_scan  # noqa: E402
from guard_scan import ChangedFile  # noqa: E402

INDEX = guard_scan.load_index(guard_scan.INDEX)
ALL = ",".join(INDEX)

# Made-up values are assembled at run time, so no file here holds a token-shaped string.
AWS = "AKIA" + "IOSFODNN7" + "EXAMPLE"
GITHUB = "gh" + "p_" + "a1B2c3D4" * 4 + "a1B2"
TEST_URL = '"https://X-Access-Token:abc@GitHub.com/O/R.git/"'
BIDI = "\u202e"
ZERO_WIDTH = "\u200b"


def added(path, text):
    """Return a file the change adds."""
    return ChangedFile(path, None, text, "added")


def edited(path, old, new):
    """Return a file the change edits."""
    return ChangedFile(path, old, new, "modified")


def hits(check, *files):
    """Return the lines of (file, line) one check reports on the added-new view of the files."""
    change = list(files)
    return [(item.file, item.line) for item in guard_scan.added_findings(
        guard_scan.REGISTRY[check], change, guard_scan.baseline(change))]
