"""The Tool line, the run summary write and the failure fingerprint of collect_run_summary."""
import contextlib
import hashlib
import json
import os
import re

from collect_run_summary_ci import moved_since, with_ci_line
from collect_run_summary_gate import LINE as GATE_LINE, gate_line
from collect_run_summary_log import PLUGIN_DIR, add_event, load, load_or_empty, log_path
from collect_run_summary_record import FAILURE_LINE, open_runs
from collect_run_summary_render import render_rest
from collect_run_summary_rows import DEFAULT_RESULT, fill_rows, unfilled
from collect_run_summary_spend import LINE as SPEND_LINE, fill_stage_spend, spend_line
from loop_md import MAX_BYTES, read, read_text, shown, stdin_text, stop, write_atomic

LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_CEILING_DIRECTORIES")


@contextlib.contextmanager
def own_repo_only():
    """Run the body with the caller's git location variables removed, so git finds the folder's own repo."""
    held = {name: os.environ.pop(name) for name in LOCATION if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(held)


def tool_version(plugin_dir):
    """Return the version in the plugin's plugin.json, or 'unmeasured' when it cannot be read or is not a version."""
    manifest = os.path.join(plugin_dir, ".claude-plugin", "plugin.json")
    try:
        if not os.path.isfile(manifest) or os.path.getsize(manifest) > MAX_BYTES:
            return "unmeasured"
        found = json.loads(read_text(manifest)).get("version")
    except (SystemExit, OSError, ValueError, AttributeError, RecursionError):
        return "unmeasured"
    if isinstance(found, str) and re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}", found):
        return found
    return "unmeasured"


def git_text(plugin_dir, *args):
    """Return the text of a git read in the plugin folder, or None when git fails or the call stops."""
    try:
        done = read(plugin_dir, *args)
    except SystemExit:
        return None
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def tool_commit(plugin_dir):
    """Return the plugin's own commit (with ' (modified)' when its folder differs), else 'unmeasured'.

    Only when git's top folder is the plugin folder or the folder that holds it as plugins/engineering-loop, and
    plugin.json is tracked at HEAD there; a plugin inside another repository or a gitfile to one gives 'unmeasured'.
    """
    root = os.path.realpath(plugin_dir)
    with own_repo_only():
        top = git_text(root, "rev-parse", "--show-toplevel") if os.path.isdir(root) else None
        if not top:
            return "unmeasured"
        top = os.path.realpath(top)
        if root not in (top, os.path.realpath(os.path.join(top, "plugins", "engineering-loop"))):
            return "unmeasured"
        rel = os.path.relpath(os.path.join(root, ".claude-plugin", "plugin.json"), top).replace(os.sep, "/")
        head = git_text(root, "rev-parse", "HEAD")
        if (git_text(top, "ls-tree", "--name-only", "HEAD", "--", rel) != rel
                or not head or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head)):
            return "unmeasured"
        changed = git_text(root, "status", "--porcelain", "--untracked-files=all", "--", ".")
    return "unmeasured" if changed is None else head + (" (modified)" if changed else "")


def tool_line(plugin_dir):
    """Return the Tool line: the plugin.json version and the git commit of the plugin folder, else 'unmeasured'."""
    return f"- Tool: engineering-loop version {tool_version(plugin_dir)} · commit {tool_commit(plugin_dir)}"


TEMPLATE = os.path.join(PLUGIN_DIR, "skills", "rules", "templates", "run-summary.md")


STARTED = re.compile(r"· Started (.+?) · Finished")


UNFINISHED_LINE = "- Unfinished:"


def unfinished_words(count):
    """Return the plain words for the agent runs that have a start and no return."""
    runs = "agent run has" if count == 1 else "agent runs have"
    return f"{count} {runs} no end: interrupted or still running"


def with_unfinished(text, held):
    """Return the summary with the open starts listed and the run not shown as finished; a line from an earlier write
    goes when nothing is open."""
    lines = [line for line in text.splitlines() if not line.startswith(UNFINISHED_LINE)]
    if held:
        at = next((number for number, line in enumerate(lines) if line.startswith("- Result:")), None)
        if at is not None and "- Result: stopped:" not in lines[at]:
            lines[at] = re.sub(r"· Finished .*$", "· Finished unmeasured", lines[at])
        lines.insert(len(lines) if at is None else at + 1,
                     f"{UNFINISHED_LINE} {unfinished_words(len(held))} ({', '.join(held)})")
    return "\n".join(lines) + "\n"


def with_tool_line(text, plugin_dir, extra=()):
    """Return the summary text with exactly one Tool line, the measured one, after the Result line, and the measured
    lines in extra (a Gate refusals or Spend line) after it, each replacing an earlier line of its own."""
    own = [GATE_LINE, SPEND_LINE]
    lines = [line for line in text.splitlines() if not line.startswith("- Tool:")
             and not any(line.startswith(mark) for mark in own if any(new.startswith(mark) for new in extra))]
    after = next((number + 1 for number, line in enumerate(lines) if line.startswith("- Result:")), len(lines))
    return "\n".join(lines[:after] + [tool_line(plugin_dir), *extra] + lines[after:]) + "\n"


def stopped_result(text, kind, reason, events):
    """Return the text with its Result line saying the run stopped, why, and when it started and last logged."""
    first, last = (events[0]["time"], events[-1]["time"]) if events else ("unmeasured", "unmeasured")
    why = shown(reason)[:200] or "no reason given"
    line = f"- Result: stopped: {kind}: {why} · Started {first} · Finished {last}"
    lines = text.splitlines()
    at = next((number for number, one in enumerate(lines) if one.startswith("- Result:")), None)
    lines[at:at + 1 if at is not None else 0] = [line]
    return "\n".join(lines) + "\n"


LEFT_OPEN = re.compile(r"(Left open \(non-blocking\): ).*$")


def with_left_open(text, left_open):
    """Return the text with the Left open list set to the caller's, when one is given."""
    if not left_open:
        return text
    return "\n".join(LEFT_OPEN.sub(lambda found: found.group(1) + shown(left_open)[:300], line)
                     for line in text.splitlines()) + "\n"


def without_model(events):
    """Return the agent runs recorded without a model."""
    return [event for event in events if event["kind"] == "agent" and "model" not in event]


def write(args):
    """Write run-summary.md from the run log; refuse when spec.md is missing or the file is another run's. A start with
    no return is listed, not refused.

    With --failed or --parked REASON the run is over without a pull request: the summary is written all the same, its
    Result saying why, from whatever the log holds (even nothing) and with no spec.md needed."""
    kind = "failed" if args.failed is not None else "parked" if args.parked is not None else None
    events = load_or_empty(args.spec_dir) if kind else load(args.spec_dir)
    if not events and not kind:
        stop(f"{log_path(args.spec_dir)} has no events")
    open_now = open_runs(events)
    held = [f"{stage} {agent}{' ' + task if task else ''}" for (stage, agent), runs in open_now.items()
            for task, _ in runs]
    path = os.path.join(args.spec_dir, "run-summary.md")
    if not kind and not os.path.isfile(os.path.join(args.spec_dir, "spec.md")):
        print(f"run summary: REFUSED ({os.path.join(args.spec_dir, 'spec.md')} is missing)")
        return 1
    started = STARTED.search(read_text(path)) if os.path.exists(path) else None
    if started and events and not started.group(1).startswith("[") and started.group(1) != events[0]["time"]:
        print(f"run summary: REFUSED ({path} is for the run started {started.group(1)}, "
              f"the log's run started {events[0]['time']}; write it again from this log)")
        return 1
    if os.path.exists(path) and not started:
        print("run summary: the existing file carries no 'Started' time to match to this log; kept as written")
    # the file is the summary sub-agent's text; the template stands in when none was written
    text = read_text(path if os.path.exists(path) else TEMPLATE)
    result = getattr(args, "result", None)
    text = fill_rows(text, events, args.spec_dir, None if result == DEFAULT_RESULT else result)
    if kind:
        text = stopped_result(text, kind, args.failed if kind == "failed" else args.parked, events)
    state, detail = getattr(args, "ci_state", None), getattr(args, "ci_detail", None)
    if state == "passed" and moved_since(args.spec_dir, getattr(args, "repo", ".")):
        state, detail = "unknown", "the branch is not at the verified commit"
    text = with_ci_line(text, state, detail)
    spend = spend_line(args.session_result)
    extra = [gate_line(args.repo, events[0]["time"] if events else None)] + ([spend] if spend else [])
    text = fill_stage_spend(text, spend is not None and "unmeasured" not in spend)
    text = render_rest(text, events, args.spec_dir, getattr(args, "repo", "."),
                       open_agents={agent for (_, agent), runs in open_now.items() if runs},
                       open_files={file for runs in open_now.values() for _, file in runs if file})
    text = with_left_open(with_tool_line(text, args.plugin_dir, extra), getattr(args, "left_open", None))
    write_atomic(path, with_unfinished(text, held))
    if held:
        print(f"run summary: {unfinished_words(len(held))} ({', '.join(held)}); listed in the file. Record `end`, or "
              "`record ... cancelled` for one that did not run, and write again to close it")
    todo = unfilled(text, read_text(TEMPLATE))
    if todo:
        print(f"run summary: still to fill before the run ends: {', '.join(todo)}")
    if without_model(events):
        print(f"run summary: {len(without_model(events))} agent run(s) have no model recorded; "
              "the Models line says 'not recorded' for them")
    print(f"run summary: wrote {path} from {len(events)} event(s)" + (f" ({kind})" if kind else ""))
    return 0


VOLATILE = (
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"), "<time>"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds|m)\b"), "<duration>"),
    (re.compile(r"(?:/tmp|/var/folders|/private/tmp)/[^\s:'\"]+"), "<tmp>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "<addr>"),
    (re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"), "<hash>"),
)


def fingerprint_of(text):
    """Return a sha256 of the failing lines of check output, with times, durations, temp paths and hashes removed."""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        for pattern, token in VOLATILE:
            line = pattern.sub(token, line)
        if line:
            lines.append(line)
    failing = [line for line in lines if FAILURE_LINE.search(line)] or lines
    return hashlib.sha256("\n".join(failing).encode("utf-8")).hexdigest()[:16]


def red_runs(args):
    """Print the red runs recorded in build, one line per locked test; exit 1 when there are none."""
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    reds = [event for event in events if event["kind"] == "red"]
    for event in reds:
        print(f"{shown(event['task'])} | {shown(event['test'])} | {shown(event['output'])}")  # a run's own text
    if not reds:
        print("red runs: none recorded; break each requirement's test yourself")
    return 0 if reds else 1


def fingerprint(args):
    """Record a task's failure fingerprint; exit 1 when the same failure came twice running."""
    text = read_text(args.file) if args.file else stdin_text()
    if not text.strip():
        stop("fingerprint needs the failing check output, from --file or stdin")
    value = fingerprint_of(text)
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    earlier = [event["fingerprint"] for event in events
               if event["kind"] == "fingerprint" and event.get("task") == args.task]
    add_event(args.spec_dir, "fingerprint", {"task": args.task, "fingerprint": value})
    if earlier and earlier[-1] == value:
        print(f"fingerprint: REPEATED {value} for {args.task}: the same failure as the last round; "
              "start no further fix round")
        return 1
    print(f"fingerprint: {value} recorded for {args.task} ({'changed' if earlier else 'first'})")
    return 0
