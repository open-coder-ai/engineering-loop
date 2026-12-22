"""Close the run-log return of an agent whose reply the orchestrator saves, when it is saved."""
from collect_run_summary_findings import findings_rel, findings_target
from collect_run_summary_log import add_event, load_or_empty
from collect_run_summary_record import open_runs

# no Bash (the hook sees no save), or read-only with no file of their own: the orchestrator saves their reply
SHELLLESS = ("spec-critic-agent", "plan-challenger-agent", "plan-reviewer-agent", "reviewer-agent",
             "security-reviewer-agent", "close-security-reviewer-agent")


def usage_tokens(events, stage, agent, rel):
    """Return the tokens the hook saw for the agent's return of a findings file not saved yet, or None when it saw none
    (the latest `usage` event of this stage, agent and file)."""
    seen = [event["tokens"] for event in events if event["kind"] == "usage" and event.get("stage") == stage
            and event.get("agent") == agent and event.get("findings_file") == rel
            and type(event.get("tokens")) is int]
    return seen[-1] if seen else None


def keep_tokens(args):
    """Keep the tokens of an agent whose reply is not saved yet (a `usage` event), for the save or the `end` that
    records its return; nothing when the tool reported none, or when the count came from notice text, which a
    subagent can write: that stays unmeasured, so a token limit warns of the run."""
    if args.tokens is None or not getattr(args, "tokens_trusted", False):
        return
    rel = findings_rel(args.spec_dir, findings_target(args.spec_dir, args.findings_file))
    add_event(args.spec_dir, "usage", {"stage": args.stage, "agent": args.agent, "task": args.task,
                                       "tokens": args.tokens, "findings_file": rel})


def close_saved(spec_dir, rel, counts):
    """Record the return of the agent (one of those above) whose open start names the saved findings file; return
    the line to print, or '' when no such start is open (an `end` by hand closed it, or the file is another's)."""
    events = load_or_empty(spec_dir)
    for (stage, agent), runs in open_runs(events).items():
        for task, file in runs:
            if agent in SHELLLESS and file == rel:
                start = next(event for event in reversed(events) if event["kind"] == "start" and all(
                    event.get(name) == value for name, value in (("stage", stage), ("agent", agent), ("task", task),
                                                                 ("findings_file", rel))))
                values = {"stage": stage, "agent": agent, "task": task, "model": start.get("model"), "read": rel,
                          "blocking": counts[0], "non_blocking": counts[1]}
                values.update({"head": start["head"]} if start.get("head") else {})  # close_review.py reads it
                values["tokens"] = usage_tokens(events, stage, agent, rel)
                add_event(spec_dir, "agent", values)
                return f"end: {stage} {agent}{' ' + task if task else ''} recorded (its return, closed by the save)"
    return ""
