"""finish asks close_review whether a blocking close-review row is open for the head it closes a split at.

It is the answer `check pr` gives a standalone run (close_review.pr_findings, which reads open_rows and
accepted_rows); this module only turns it into one line for the split's status. A split whose run log shows no close
review begun is not asked, as for `check pr`. A run log, findings file or accept record that cannot be read raises
CannotRead (the driver's exit 2), never a pass.
"""
import close_review
from gate_base import CannotCheck


class CannotRead(Exception):
    """The close review of the split could not be read, so finish cannot say whether it may close."""


def refusal(spec_dir, head):
    """Return the reason finish must not close the split at the full commit id head, or None when it may."""
    try:
        found = close_review.pr_findings(spec_dir, head.lower())
    except CannotCheck as error:
        raise CannotRead(f"{error}; a person reads the split folder") from error
    return "; ".join(found) or None
