"""The tasks a failed verify adds to a plan: counted apart from the spec's Size line, each tied to what failed."""
import os
import re

from check_sizing import task_id
from collect_run_summary_log import add_event, load_or_empty
from loop_md import section
from verify_record_base import header, read
from verify_record_table import results_findings, rows

SCOPE = re.compile(r"(?:Built but not in the plan|In \"Not doing\" but built|Constraints broken):[ \t]*([^·\n]*)")
NOTHING = re.compile(r"(?:none|nothing)\b|(?:no|-)?$", re.IGNORECASE)  # how a scope line says it found nothing
OF_SCOPE = "a scope finding of verify"


def verified(spec_dir):
    """Return the commit verify.md is about, or None."""
    return header(read(os.path.join(spec_dir, "verify.md")) or "")[0]


def failed_verify(spec_dir, events):
    """Return (the requirements the sealed verify.md fails, how many scope findings go with them); nothing when the run
    log holds no verifier's return or the table is not the one that was sealed."""
    text = read(os.path.join(spec_dir, "verify.md")) or ""
    returns = [event for event in events if event["kind"] == "agent"]
    since = max((at for at, event in enumerate(returns) if event.get("agent") == "verifier-agent"), default=None)
    if since is None or results_findings(text):
        return set(), 0
    failed = {cells[0] for cells in rows(text) if cells[5].strip().lower() == "fail"}
    scope = sum(not NOTHING.match(value.strip()) for value in SCOPE.findall("\n".join(section(text, "Scope"))))
    answers = [event.get("blocking", 0) for event in returns[since:]
               if "/findings-evidence" in str(event.get("read"))]
    return failed, scope + (answers[-1] if answers else 0)


def ordered(spec_dir, plan_text, most):
    """Return {task: what failed} for the plan's tasks after the first `most` that a failed verify ordered.

    Each names only requirements verify.md fails, none of them another fix task's, or answers one scope finding. A task
    counted once stays counted: the next verify writes the table anew.
    """
    from check_coverage import cited_ids, entry_field, task_entry  # at the call: check_coverage imports this module
    events = load_or_empty(spec_dir)
    held = {event["task"]: event for event in events if event["kind"] == "fix-task"}
    failed, scope = failed_verify(spec_dir, events)
    now, found = verified(spec_dir), {}
    for task in list(dict.fromkeys(filter(None, map(task_id, section(plan_text, "Tasks")))))[most:]:
        named = set(cited_ids(entry_field("\n".join(task_entry(plan_text, task)), "Requirements"))[0])
        if task in held:
            found[task] = held[task]["why"]
            if held[task].get("commit") == now:  # it answers this very record, so no other task does
                failed, scope = failed - named, scope - (found[task] == OF_SCOPE)
        elif named and named <= failed:
            failed -= named
            found[task] = f"verify failed {', '.join(sorted(named))}"
        elif scope > 0:
            scope -= 1
            found[task] = OF_SCOPE
    return found


def keep(spec_dir, found):
    """Record the fix tasks of a plan that passed its check, each once."""
    held = {event["task"] for event in load_or_empty(spec_dir) if event["kind"] == "fix-task"}
    for task, why in found.items():
        if task not in held:
            add_event(spec_dir, "fix-task", {"task": task, "why": why, "commit": verified(spec_dir)})
