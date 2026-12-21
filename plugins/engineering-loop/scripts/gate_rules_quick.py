"""The loop gate's two rules for a standalone quick-path run (quick_record.py): approval and security trigger."""
import quick_record
from gate_base import CannotCheck, git


def quick_rule(folder, check):
    """Return check()'s findings when the folder is on the quick path, else none; an unreadable record is exit 2."""
    try:
        return check() if folder and quick_record.is_quick(folder) else []
    except SystemExit as error:
        raise CannotCheck("the quick path's record in the loop's home could not be read") from error


def rule_quick_approved(folder):
    """Refuse a build commit, push or pull request while the person's approval of this spec and plan is missing or the
    spec or plan changed after it."""
    return quick_rule(folder, lambda: quick_record.approval_findings(folder))


def rule_quick_trigger(repo, folder, head, base):
    """Refuse a pull request with no security trigger record for this head and base, or one that says triggered with
    no finished close security review."""
    full = lambda ref: git(repo, "rev-parse", "--verify", ref + "^{commit}").strip().lower()  # noqa: E731
    return quick_rule(folder, lambda: quick_record.trigger_findings(folder, full(head), full(base)))
