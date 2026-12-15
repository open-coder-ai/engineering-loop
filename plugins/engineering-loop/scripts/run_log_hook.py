"""Hook on the Agent tool: record an agent's begin and end in the run log, and print one visible line for each."""
import contextlib
import io
import json
import os
import re
import shlex
import sys
import traceback
from types import SimpleNamespace

MARK = re.compile(r"^[ \t>*-]*RUN-LOG:[ \t]*(.*)$", re.MULTILINE)
KEYS = ("spec", "stage", "agent", "task", "findings", "head", "model")


def read_call(text):
    """Return the hook's input as a dict, or {} when it is not one."""
    try:
        call = json.loads(text)
    except ValueError:
        return {}
    return call if isinstance(call, dict) else {}


def run_log_line(prompt):
    """Return {key: value} from the prompt's first RUN-LOG line (the rules' run-log.md, Agent calls), or None."""
    found = MARK.search(prompt) if isinstance(prompt, str) else None
    if not found:
        return None
    try:
        words = shlex.split(found.group(1))
    except ValueError:
        words = found.group(1).split()
    pairs = [word.partition("=") for word in words]
    return {key: value for key, _, value in pairs if key in KEYS and value}


def short(agent):
    """Return the name a person reads: planner-agent is planner."""
    return agent.removesuffix("-agent")


def taken(seconds):
    """Return a duration as 45s, 12m30s or 1h02m."""
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def whole(value):
    """Return value when it is a plain count (an int, not a bool, 0 to 999,999,999), else None."""
    return value if type(value) is int and 0 <= value <= 999_999_999 else None


def arguments(call, fields):
    """Return the command-line namespace collect_run_summary's begin and end read, from the call and its fields."""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    model = tool.get("model") if isinstance(tool.get("model"), str) and tool.get("model") else None
    return SimpleNamespace(
        spec_dir=fields["spec"], stage=fields["stage"], agent=fields["agent"], task=fields.get("task"),
        model=model or fields.get("model") or "inherit", head=fields.get("head"),
        findings_file=fields.get("findings"), runs=None, tokens=None, settings=None, wrong_report=False,
        amend=False, blocking=None, non_blocking=None)


def duration(call, args, events):
    """Return the seconds the agent ran: what the tool reported, else since its latest start; None if unknown."""
    reply = call.get("tool_response") if isinstance(call.get("tool_response"), dict) else {}
    reported = whole(reply.get("totalDurationMs"))
    if reported is not None:
        return reported // 1000
    import loop_paths
    mine = [event for event in events if event.get("kind") == "start" and all(
        event.get(name) == getattr(args, name) for name in ("stage", "agent", "task"))]
    if not mine:
        return None
    return (loop_paths.parse_utc(loop_paths.utc_now()) - loop_paths.parse_utc(mine[-1]["time"])).total_seconds()


def quiet(function, args):
    """Run a begin or end command with its output kept; return (exit code, its printed lines)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = function(args)
        except SystemExit as stopped:
            code = stopped.code if isinstance(stopped.code, int) and stopped.code else 2
    return code, [line for line in out.getvalue().splitlines() if line.strip()]


def pre(args):
    """Record the start. Return (message, exit code): exit 2 only when the budget is reached; any other refusal
    prints a line and lets the call through."""
    import collect_run_summary_agent as agent
    code, lines = quiet(agent.begin, args)
    if code == 0:
        return "started" + (f" (model {args.model})" if args.model != "inherit" else ""), 0
    reason = "; ".join(lines) or f"begin exited {code}"
    if code == 1:
        return f"budget reached, start no agent ({reason})", 2
    return f"start not recorded ({reason})", 0


def post(call, args):
    """Record the return, only when its start was recorded and, with a findings file, when it is saved and its count
    holds. Return (message, 0)."""
    import collect_run_summary_agent as agent
    import collect_run_summary_findings as findings
    import collect_run_summary_log as log
    import collect_run_summary_record as record
    events = log.load_or_empty(args.spec_dir)
    ran = duration(call, args, events)
    took = f" {taken(ran)}" if ran is not None else ""
    reply = call.get("tool_response") if isinstance(call.get("tool_response"), dict) else {}
    args.tokens = whole(reply.get("totalTokens"))
    open_starts = record.open_runs(events).get((args.stage, args.agent), [])
    if not open_starts:
        return f"done{took}; no start was recorded for it, so its return is not recorded", 0
    if args.findings_file and not os.path.isfile(findings.findings_target(args.spec_dir, args.findings_file)):
        return f"done{took}; reply not saved yet: save it, then run end --findings-file {args.findings_file}", 0
    if not args.findings_file and any(file for task, file in open_starts if task == args.task):
        return f"done{took}; its start named a findings file: add findings= to the RUN-LOG line", 0
    code, lines = quiet(agent.end, args)
    if code == 0:
        return f"done{took}", 0
    return f"done{took}; return not recorded ({'; '.join(lines) or f'end exited {code}'})", 0


def notice(text, code=0):
    """Print the one line a person sees, as the hook's systemMessage, and return the exit code."""
    if code == 2:
        print(f"Engineering loop: {text}", file=sys.stderr)
    else:
        print(json.dumps({"systemMessage": text}))
    return code


def main(argv=None, stdin=None):
    """Run the hook for the event in argv[0] (pre or post); exit 0 always, 2 only for a reached budget."""
    event = (argv if argv is not None else sys.argv[1:])[:1]
    call = read_call((stdin or sys.stdin).read())
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    fields = run_log_line(tool.get("prompt"))
    if event not in (["pre"], ["post"]) or fields is None:
        return 0  # an agent call that is not a loop agent's: nothing to record, nothing to print
    label = f"[{fields.get('stage', '?')}] {short(fields.get('agent', '?'))}"
    try:
        missing = [key for key in ("spec", "stage", "agent") if key not in fields]
        if missing:
            return notice(f"{label} run-log: no {', '.join(missing)} on the RUN-LOG line; not recorded")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import collect_run_summary_log as log
        if fields["stage"] not in log.STAGES:
            return notice(f"{label} run-log: stage {fields['stage']!r} is not one of {', '.join(log.STAGES)}")
        args = arguments(call, fields)
        text, code = pre(args) if event == ["pre"] else post(call, args)
        return notice(f"{label} {text}", code)
    except BaseException as error:  # noqa: BLE001  fail open: a hook that breaks must never stop the agent call
        traceback.print_exc(file=sys.stderr)
        return notice(f"{label} run-log hook failed ({type(error).__name__}); this call was let through, not recorded")


if __name__ == "__main__":
    sys.exit(main())
