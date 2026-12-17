"""The record command of collect_run_summary: red-output, finding-check and pack-item refusals."""
import re

from collect_run_summary_findings import round_family
from collect_run_summary_log import (
    PLAN_GAP_LIMIT,
    REVIEWERS,
    add_event,
    given,
    load_or_empty,
)
from collect_run_summary_stubs import stub_refusal
from loop_md import stop

PACK_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.:/-]{0,79}\Z")


SETUP_FAILURE = re.compile(r"ImportError|ModuleNotFoundError|SyntaxError|IndentationError|NameError|collected 0 items"
                           r"|no tests ran|Ran 0 tests|cannot find module|cannot find package|cannot find symbol"
                           r"|could not compile|compilation (?:error|failed)|\berror\[E\d+\]|\berror TS\d+"
                           r"|command not found|no such file or directory|\bENOENT\b|\bundefined: |build failed",
                           re.IGNORECASE)


FILE_EXTENSIONS = ("py", "js", "ts", "tsx", "jsx", "rs", "go", "rb", "java", "kt", "php", "cs", "c", "cc", "cpp", "mjs")


def test_name(test):
    """Return the part of --test after its last '::', ':', '.' or space, with a trailing [parameters] dropped."""
    text = re.sub(r"\[[^\]]*\]$", "", test.strip())
    return re.split(r"::|[:. ]", text)[-1]


ZERO_FAILURES = re.compile(r"\b0\s+(?:failed|failures?|errors?)\b|\b(?:failures?|errors?|failed)\s*[=:]\s*0\b"
                           r"|\bno\s+(?:failures?|errors?)\b|\bpassed\b(?!.*\b(?:failed|error))", re.IGNORECASE)
FAILURE_TOKEN = re.compile(r"\bFAILED\b|\bFAIL\b|\bFAILURE\b|AssertionError|\b[1-9]\d*\s+(?:failed|failures?|errors?)\b"
                           r"|\b(?:failures?|errors?|failed)\s*[=:]\s*[1-9]|\bERROR\b|\b\w*Error\b|\bpanic\b|Traceback"
                           r"|\bexpected\b|\bassert", re.IGNORECASE)


def real_failure(output):
    """Return whether a red line reports a failure, not a pass or a zero failure count."""
    stripped = ZERO_FAILURES.sub(" ", output)
    return bool(FAILURE_TOKEN.search(stripped))


def red_refusal(test, output):
    """Return why a red --output is refused, or '' when it is one line that shows the named test failing."""
    name = test_name(test)
    if name in FILE_EXTENSIONS:
        return f"--test {test!r} names a file, not a test: give the test's own name"
    if "\n" in output.strip() or not FAILURE_LINE.search(output) or not real_failure(output):
        return "red --output is the runner's one failing line for the test (it names an error, failure or assertion)"
    if SETUP_FAILURE.search(output):
        return "red --output shows a setup failure (import, syntax or name error, no test run), not the test failing"
    whole = re.sub(r"\[[^\]]*\]$", "", test.strip())

    def word(text):
        """Return whether the output holds the text as a whole word."""
        return re.search(rf"(?<![A-Za-z0-9_]){re.escape(text)}(?![A-Za-z0-9_])", output)

    if not name or not word(name):
        return f"red --output does not name the test {name!r} (--test after its last '::', ':', '.' or space)"
    if re.fullmatch(r"[a-z]+", name) and name != whole and not word(whole):
        return f"red --output names only {name!r}, a plain word; it must carry the whole test name {whole!r}"
    return ""


FAILURE_LINE = re.compile(r"error|fail|assert|exception|traceback|panic|expected", re.IGNORECASE)


def begin_files(events):
    """Return (event, findings file its run's start named, or None) for each event; an agent record pairs with the
    earliest open start of the same stage, agent and task."""
    open_starts_, paired = {}, []
    for event in events:
        key = (event.get("stage"), event.get("agent"), event.get("task"))
        if event["kind"] == "start":
            open_starts_.setdefault(key, []).append(event.get("findings_file"))
        named = None
        if event["kind"] in ("agent", "cancelled") and open_starts_.get(key):
            named = open_starts_[key].pop(0)
        paired.append((event, named))
    return paired


def open_runs(events):
    """Return {(stage, agent): [(task, findings file or None), ...]} for the starts no return or cancel has closed.

    Keyed on stage and agent, as `write` balances them. A return that read a file closes the start that named it; any
    other return closes a start that named none; a cancel closes any start. Each prefers its own task, then the oldest.
    """
    held = {}
    for event in events:
        if event["kind"] not in ("start", "agent", "cancelled"):
            continue
        runs = held.setdefault((str(event.get("stage")), str(event.get("agent"))), [])
        task = event.get("task")
        if event["kind"] == "start":
            runs.append((task, event.get("findings_file")))
            continue
        fits = runs
        if event["kind"] == "agent":
            read = event.get("read")
            fits = [run for run in runs if run[1] == read] or [
                run for run in runs if run[1] and read and round_family(run[1]) == round_family(read)]
        closed = ([run for run in fits if run[0] == task] or fits)[:1]
        if closed:
            runs.remove(closed[0])
    return held


def return_refusal(events, args, command):
    """Return why a return is refused, or '': the agent has a start and a return, and no start of it is still open,
    so this return is a second one for the same start. A return with no start at all, or with a start still open, is
    not refused."""
    key = (str(args.stage), str(args.agent))
    ours = [event for event in events if (str(event.get("stage")), str(event.get("agent"))) == key]
    starts = [event for event in ours if event["kind"] == "start"]
    returns = [event for event in ours if event["kind"] == "agent"]
    if not starts or not returns or open_runs(events).get(key):
        return ""
    name = " ".join(part for part in (args.stage, args.agent, args.task) if part)
    return (f"{command}: REFUSED, nothing recorded; {name} is already recorded (its return is at "
            f"{returns[-1]['time']}) and no start of it is open; record a start (begin) before a second return")


def named_file_refusal(events, args, command):
    """Return why a return with no findings file is refused, or '': every open start of this stage, agent and task
    named one, so its counts are the saved file's and a typed count (or none) cannot close it."""
    named = [file for task, file in open_runs(events).get((str(args.stage), str(args.agent)), [])
             if task == args.task]
    if not named or not all(named):
        return ""
    name = " ".join(part for part in (args.stage, args.agent, args.task) if part)
    return (f"{command}: REFUSED, nothing recorded; the start of {name} named a findings file, so its return is "
            "recorded from that file, never from typed counts: save the reply, then end --findings-file [that file]")


def pack_item_refusal(args):
    """Return why --pack-item is refused: a name that is not plain text, or a use outside a finding record."""
    items = getattr(args, "pack_item", None) or []
    if items and getattr(args, "kind", "finding-check") != "finding-check":
        return "--pack-item is only for finding-check"
    bad = [item for item in items if not PACK_ITEM.fullmatch(item)]
    return (f"--pack-item {bad[0][:40]!r} is not a check-pack item name (letters, digits, space and _.:/-, "
            "at most 80 characters)") if bad else ""


BRANCH = "branch"  # the task name of a branch-level finding: the branch review reads the whole diff, so it has no task


def of_task(event, task):
    """Say whether a run-log event belongs to a task; the branch's own events are those with no task, or `branch`."""
    return event.get("task") in (None, BRANCH) if task == BRANCH else event.get("task") == task


def finding_check_refusal(args):
    """Return why a finding-check is refused: a negative count, or counts not adding to the task's blocking findings."""
    refusal = pack_item_refusal(args)
    if refusal:
        return refusal
    counts = {"reproduced": args.reproduced, "security-routed": args.security_routed, "sent-back": args.sent_back}
    if any(value is not None and value < 0 for value in counts.values()):
        return "finding-check counts cannot be negative"
    if None in counts.values():
        return ""
    events = load_or_empty(args.spec_dir)
    replies = {event["reply"] for event in events if event["kind"] == "recheck" and event.get("reply")}
    ends = [event for event, begun in begin_files(events) if event["kind"] == "agent"
            and of_task(event, args.task) and event.get("agent") in REVIEWERS and "blocking" in event
            and (begun or "") not in replies]
    if not ends:
        return (f"finding-check: no reviewer return with a blocking count is recorded for {args.task}, "
                "so its counts cannot be checked")
    earlier = sum(event["reproduced"] + event.get("sent_back", 0) + event["security_routed"]
                  for event in events if event["kind"] == "finding-check" and event["task"] == args.task)
    left = sum(event["blocking"] for event in ends) - earlier
    if sum(counts.values()) != left:
        return (f"finding-check: reproduced + sent back + security routed is {sum(counts.values())}, but {args.task} "
                f"has {left} blocking finding(s) not yet tested in its recorded reviewer returns")
    return ""


def record(args):
    """Append one event to the run log; a red record must be one line that shows a failure."""
    if args.kind != "finding-check" and getattr(args, "pack_item", None):
        stop(pack_item_refusal(args))
    if args.kind == "finding-check":
        args.task = args.task or BRANCH
        refusal = finding_check_refusal(args)
        if refusal:
            stop(refusal)
    if args.kind == "red" and args.output is not None and args.test is not None:
        refusal = red_refusal(args.test, args.output)
        if not refusal and "NotImplementedError" in args.output:
            refusal = stub_refusal(args.repo, getattr(args, "stub", None) or [], args.test)
        if refusal:
            stop(refusal)
    if args.kind == "cancelled" and not open_starts(args):
        stop(f"cancelled: no open start is recorded for stage {args.stage}, {args.agent}; "
             "record 'start' (begin) before the agent is cancelled")
    if args.kind in ("agent", "task"):
        events = load_or_empty(args.spec_dir)  # a damaged log stops here: a new line is never joined to a cut one
        refusal = args.kind == "agent" and (return_refusal(events, args, "record") or
                                            named_file_refusal(events, args, "record"))
        if refusal:
            stop(refusal)
    add_event(args.spec_dir, args.kind, given(args))
    print(f"recorded: {args.kind}")
    if args.kind == "plan-gap":
        count = sum(1 for event in load_or_empty(args.spec_dir) if event["kind"] == "plan-gap"
                    and event["task"] == args.task)
        if count >= PLAN_GAP_LIMIT:
            print(f"third PLAN GAP: the task fails ({args.task} has {count} PLAN GAPs recorded); "
                  "mark it failed and its dependents blocked")
            return 1
        print(f"plan-gap: {count} of {PLAN_GAP_LIMIT - 1} allowed for {args.task}")
    if args.kind == "spec-gap" and sum(1 for event in load_or_empty(args.spec_dir) if event["kind"] == "spec-gap") > 1:
        print(f"second SPEC GAP in this run: {args.task} fails, with the finding as the reason")
        return 1
    return 0


def open_starts(args):
    """Return how many starts of the stage and agent have neither an agent return nor a cancelled record."""
    held = 0
    for event in load_or_empty(args.spec_dir):
        if event.get("stage") == args.stage and event.get("agent") == args.agent:
            held += {"start": 1, "agent": -1, "cancelled": -1}.get(event["kind"], 0)
    return held


def refuse_second_start(args, name):
    """Stop a by-hand `begin` (not the hook's) for an agent with no findings file that already has an open start of
    the same stage, agent and task: the hook already records it, so it would count twice."""
    if getattr(args, "from_hook", False) or args.findings_file:
        return
    held = open_runs(load_or_empty(args.spec_dir)).get((str(args.stage), str(args.agent)), [])
    if any(task == args.task and file is None for task, file in held):
        stop(f"begin: {name} already has a start with no return; the hook records every start of an agent whose "
             "prompt has a RUN-LOG line, so a second one would count it twice. Record nothing, or, if that run "
             "never returned, record it cancelled first")
