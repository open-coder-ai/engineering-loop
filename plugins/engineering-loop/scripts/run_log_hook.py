"""Hook on the Agent tool: record an agent's begin and end in the run log, and print one visible line for each. Its
`stop` branch is wired for Codex only (hooks/codex-hooks.json, SubagentStop; not seen in a real Codex run).
hooks/claude-hooks.json has no such entry (the owner's edit): there a background return is recorded at the next Agent
call's pre or post hook."""
import json
import os
import re
import shlex
import sys
import time
import traceback
from types import SimpleNamespace

import run_log_background as back
from run_log_refusals import log_refusal, model_group, model_refusal, quiet, short  # noqa: F401

MARK = re.compile(r"^[ \t>*-]*RUN-LOG:[ \t]*(.*)$", re.MULTILINE)
RETRIES = 4  # more tries of a busy end, PAUSE seconds apart: the bound
PAUSE = 0.5
KEYS = ("spec", "stage", "agent", "task", "findings", "head", "model")


def read_call(text):
    """Return the hook's input as a dict, or {} when it is not one."""
    try:
        call = json.loads(text)
    except ValueError:
        return {}
    return call if isinstance(call, dict) else {}


WORD = re.compile(r"""(?:"[^"]*"|'[^']*'|\S)+""")
QUOTED = re.compile(r"""=(["'])(.*)\1$""")
WHOLE = re.compile(r"""^(["'])([a-z_]+=[^"']*)\1$""")  # a whole word in quotes: 'spec=...'


def line_words(text, windows):
    """Return the words of a RUN-LOG line. On Windows a backslash is part of a path, never an escape: the words keep
    them, and one pair of quotes around the value, or around the whole word, is dropped (as the shell would)."""
    if windows:
        return [QUOTED.sub(r"=\2", WHOLE.sub(r"\2", word)) for word in WORD.findall(text)]
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def run_log_line(prompt, windows=os.name == "nt"):
    """Return {key: value} from the prompt's first RUN-LOG line (the rules' run-log.md, Agent calls), or None."""
    found = MARK.search(prompt) if isinstance(prompt, str) else None
    if not found:
        return None
    words = line_words(found.group(1), windows)
    pairs = [word.partition("=") for word in words]
    fields = {key: value for key, _, value in pairs if key in KEYS and value}
    if "spec" in fields:
        import lean_place  # here: only a call with a RUN-LOG line needs it
        fields["spec"] = lean_place.real(fields["spec"])
    return fields


def spec_folder(path):
    """Say whether spec= names a spec folder: one with spec.md, feature.md or item.json, or a numbered feature folder
    (a lean run's helpers run before any of them is written)."""
    import loop_paths
    return (any(os.path.isfile(os.path.join(path, name)) for name in ("spec.md", "feature.md", "item.json"))
            or bool(loop_paths.SPEC_FOLDER.match(os.path.basename(os.path.normpath(path)))) and os.path.isdir(path))


def taken(seconds):
    """Return a duration as 45s, 12m30s or 1h02m."""
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def whole(value):
    """Return value when it is a plain count (an int, not a bool, 0 to 999,999,999), else None."""
    return value if type(value) is int and 0 <= value <= 999_999_999 else None


def task_of(fields):
    """Return the task a call's records carry: the close review's is always `close` (from its agent and stage, never
    from the line), any other agent's is the line's task."""
    import close_witness
    if fields.get("agent") == close_witness.AGENT and fields.get("stage") == "ship":
        return close_witness.TASK
    return fields.get("task")


def arguments(call, fields):
    """Return the command-line namespace collect_run_summary's begin and end read, from the call and its fields."""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    model = tool.get("model") if isinstance(tool.get("model"), str) and tool.get("model") else None
    return SimpleNamespace(
        spec_dir=fields["spec"], stage=fields["stage"], agent=fields["agent"], task=task_of(fields),
        model=model or fields.get("model") or "inherit", head=fields.get("head"), from_hook=True,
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


def pre(args):
    """Record the start. Return (message, exit code): exit 2 when the call names no model, the run log cannot be
    read, or the budget is reached; any other refusal prints a line and lets the call through."""
    import collect_run_summary_agent as agent
    refused = model_refusal(args) or log_refusal(args)
    if refused:
        return refused, 2
    code, lines = quiet(agent.begin, args)
    if code == 0:
        return "started" + (f" (model {args.model})" if args.model != "inherit" else ""), 0
    reason = "; ".join(lines) or f"begin exited {code}"
    if code == 1:
        return f"budget reached, start no agent ({reason})", 2
    if code == agent.LOCK_BUSY:
        lock = "run log" if "error: run log:" in reason else "budget"  # the message names the lock that stayed held
        return f"{lock} lock busy, start no agent; try again once the other start is done ({reason})", 2
    return f"start not recorded ({reason})", 0


def returned(args, ran, events):
    """Record an agent's return, only when its start was recorded and, with a findings file, when it is saved and its
    count holds. Return (the words to print after the label, whether the start is now closed)."""
    import collect_run_summary_agent as agent
    import collect_run_summary_findings as findings
    import collect_run_summary_record as record
    from collect_run_summary_close import keep_tokens
    took = f" {taken(ran)}" if ran is not None else ""
    open_starts = record.open_runs(events).get((args.stage, args.agent), [])
    if not open_starts:
        return f"done{took}; no start was recorded for it, so its return is not recorded", False
    if args.findings_file and not os.path.isfile(findings.findings_target(args.spec_dir, args.findings_file)):
        quiet(keep_tokens, args)  # the save that records the return comes later: keep what the tool said
        return f"done{took}; reply not saved yet: save it, then run end --findings-file {args.findings_file}", False
    if not args.findings_file and any(file for task, file in open_starts if task == args.task):
        return f"done{took}; its start named a findings file: add findings= to the RUN-LOG line", False
    code, lines = quiet(agent.end, args)
    for _ in range(RETRIES):
        if code != agent.LOCK_BUSY:
            break
        time.sleep(PAUSE)
        code, lines = quiet(agent.end, args)
    if code == 0:
        return f"done{took}", True
    return f"done{took}; return not recorded ({'; '.join(lines) or f'end exited {code}'})", False


def post(call, args):
    """Record the return of a foreground agent (see returned); a background launch records none, its notice does.
    Return (message, 0)."""
    import collect_run_summary_log as log
    events = log.load_or_empty(args.spec_dir)
    if back.launched_in_background(call):
        return (f"launched in the background; its end is recorded when its completion notice arrives (if it is not, "
                f"run collect_run_summary.py end {args.spec_dir} --stage {args.stage} --agent {args.agent}"
                f"{f' --task {args.task}' if args.task else ''}"
                f"{f' --findings-file {args.findings_file}' if args.findings_file else ''})"), 0
    reply = call.get("tool_response") if isinstance(call.get("tool_response"), dict) else {}
    args.tokens, args.tokens_trusted = whole(reply.get("totalTokens")), True  # the tool's own count
    return returned(args, duration(call, args, events), events)[0], 0


def notice(text, code=0):
    """Print what a person sees, as the hook's systemMessage, and return the exit code. A refused start brings nothing
    else, and what waits for the person goes on waiting."""
    if code == 2:
        print(f"run-log hook: {text}", file=sys.stderr)
    elif not back.handed_out(text) and text:
        print(json.dumps({"systemMessage": text}))
    return code


def main(argv=None, stdin=None):
    """Run the hook for the event in argv[0] (pre, post or stop) and the client after --agent (none: Claude Code, or
    Copilot by its input); exit 0, or 2 for a reached budget, a missing model or an unreadable run log."""
    words = argv if argv is not None else sys.argv[1:]
    event = words[:1]
    if stdin is None:
        from loop_md import stdin_text  # UTF-8 whatever the console's code page is
        call = read_call(stdin_text())
    else:
        call = read_call(stdin.read())
    import run_log_clients
    event, call = run_log_clients.as_claude(event, call, words[2] if words[1:2] == ["--agent"] and words[2:] else None)
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    fields = run_log_line(tool.get("prompt"))
    if event not in (["pre"], ["post"], ["stop"]):
        return 0
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    closed = back.close_finished(call, sys.modules[__name__])
    back.STARTS = call if event == ["pre"] else {}
    if event == ["stop"] or fields is None:  # a call that is not a loop agent's: nothing of its own to record
        return notice("; ".join(closed))
    label = f"[{fields.get('stage', '?')}] {short(fields.get('agent', '?'))}"
    try:
        missing = [key for key in ("spec", "stage", "agent") if key not in fields]
        if missing:
            return notice(f"{label} run-log: no {', '.join(missing)} on the RUN-LOG line; not recorded")
        import collect_run_summary_log as log
        if fields["stage"] not in log.STAGES:
            return notice(f"{label} run-log: stage {fields['stage']!r} is not one of {', '.join(log.STAGES)}")
        if not spec_folder(fields["spec"]):
            return notice(f"{label} run-log: spec= {fields['spec']!r} is not a spec folder (no spec.md, item.json or "
                          "feature.md, and no number in its name); not recorded")
        args = arguments(call, fields)
        import agent_seal
        import records_step
        args.own_model = event == ["pre"] and args.model == "inherit" and agent_seal.own_model(call, args.spec_dir)
        text, code = pre(args) if event == ["pre"] else post(call, args)
        if code == 0:
            import agent_seal_review
            said = agent_seal.on_call(event[0], call, args.spec_dir)
            said = agent_seal_review.on_call(event[0], call, {**fields, "task": args.task}) or said
            text += f"; {said}" if said else ""
        if event == ["pre"] and code == 0:
            try:
                back.note_lead(call, args.spec_dir, quiet)
            except Exception as error:  # noqa: BLE001  the start is recorded: say only that the lead note failed
                traceback.print_exc(file=sys.stderr)
                text += f"; the lead note failed ({type(error).__name__}: {error})"
        return notice("; ".join([f"{label} {text}", *closed, *records_step.SAID]), code)
    except BaseException as error:  # noqa: BLE001  fail open: a hook that breaks must never stop the agent call
        traceback.print_exc(file=sys.stderr)
        what = ("this call was let through, not recorded" if event == ["pre"]
                else "the call had already run; its return is not recorded")
        return notice(f"{label} run-log hook failed ({type(error).__name__}: {error}); {what}")


if __name__ == "__main__":
    sys.exit(main())
