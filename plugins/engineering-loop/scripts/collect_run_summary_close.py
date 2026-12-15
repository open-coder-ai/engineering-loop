"""Close the run-log return of an agent whose reply the orchestrator saves, when it is saved."""
from collect_run_summary_log import add_event, load_or_empty
from collect_run_summary_record import open_runs

# no Bash (the hook sees no save), or read-only with no file of their own: the orchestrator saves their reply
SHELLLESS = ("spec-critic-agent", "plan-challenger-agent", "plan-reviewer-agent", "reviewer-agent",
             "security-reviewer-agent", "close-security-reviewer-agent")


def close_saved(spec_dir, rel, counts):
    """Record the return of the agent (one of those above) whose open start names the saved findings file; return
    the line to print, or '' when no such start is open (an `end` by hand closed it, or the file is another's)."""
    events = load_or_empty(spec_dir)
    for (stage, agent), runs in open_runs(events).items():
        for task, file in runs:
            if agent in SHELLLESS and file == rel:
                start = next(event for event in reversed(events) if event["kind"] == "start" and all(
                    event.get(name) == value for name, value in (("stage", stage), ("agent", agent), ("task", task))))
                values = {"stage": stage, "agent": agent, "task": task, "model": start.get("model"), "read": rel,
                          "blocking": counts[0], "non_blocking": counts[1]}
                values.update({"head": start["head"]} if start.get("head") else {})  # close_review.py reads it
                add_event(spec_dir, "agent", values)
                return f"end: {stage} {agent}{' ' + task if task else ''} recorded (its return, closed by the save)"
    return ""
