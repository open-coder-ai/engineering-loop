"""The begin and end commands of collect_run_summary, and saving a findings reply or diff evidence."""
import json
import os
import re

from collect_run_summary_budget import HOOK_LOCK_WAIT, LOCK_BUSY, budget_lock, budget_state  # noqa: F401
from collect_run_summary_findings import (
    check_findings,
    file_lines,
    findings_rel,
    findings_target,
    given_paths,
    recovers,
    recovery,
    tidy_findings,
)
from collect_run_summary_log import (
    MODEL_GROUPS,
    add_event,
    given,
    load,
    load_or_empty,
    log_lock,
    log_path,
)
from collect_run_summary_close import close_saved, usage_tokens
from collect_run_summary_plan import plan_template_version
from collect_run_summary_record import named_file_refusal, open_runs, refuse_second_start, return_refusal
from collect_run_summary_reply import reply_text
from loop_md import read_text, shown, stop, write_atomic


def where(args):
    """Return 'stage agent task' for the agent a command line names."""
    return " ".join(part for part in (args.stage, args.agent, args.task) if part)


def agent_name_refusal(name):
    """Return why begin refuses an agent name, or '' for a name the plugin ships (MODEL_GROUPS names them all)."""
    known = sorted(agent for agents in MODEL_GROUPS.values() for agent in agents)
    if name in known:
        return ""
    return f"begin: unknown agent name {name!r}; accepted: {', '.join(known)}"


def begin(args):
    """Check the budget and, only when there is room, record the start of one agent run: one call, one line."""
    refusal = agent_name_refusal(args.agent)
    if refusal:
        stop(refusal)
    with budget_lock(args.spec_dir, wait=HOOK_LOCK_WAIT if getattr(args, "from_hook", False) else None):
        return begin_locked(args)


def note_close_review(args):
    """Note a close security review's begin in the loop's home (close_witness), where the gate finds it if the run log
    later loses the start; an unreadable record stops begin (exit 2) and leaves the file as it was."""
    import close_witness  # here: it reads the gate's record names, which no other begin needs
    if (args.agent, args.task) != (close_witness.AGENT, close_witness.TASK):
        return
    try:
        close_witness.note_begun(args.spec_dir, args.head or "")
    except (OSError, ValueError, TypeError) as error:
        stop(f"begin: the close review's begin could not be noted in the loop's home ({error}); a person fixes or "
             "removes close-review-accepted.json")


def begin_locked(args):
    """Do begin's budget check and start record; the caller holds the budget lock."""
    over, shown = budget_state(args.spec_dir, args.runs, args.tokens, args.settings)
    if over:
        print(f"begin: REFUSED, budget REACHED ({'; '.join(over)}); start no agent and record no start")
        print(f"- {shown}")
        return 1
    refuse_second_start(args, where(args))
    values = given(args)
    values["tokens"] = None
    if args.stage == "plan":
        values["plan_template"] = plan_template_version()  # the plan check refuses a plan that lost this marker
    if args.findings_file:
        target = findings_target(args.spec_dir, args.findings_file)
        if os.path.exists(target):
            stop(f"begin: {args.findings_file} exists; an earlier round's file is never overwritten "
                 "(name this one -round2, -round3)")
        values["findings_file"] = findings_rel(args.spec_dir, target)
        for (stage, agent), runs in open_runs(load_or_empty(args.spec_dir)).items():
            for task, file in runs:
                if file == values["findings_file"]:
                    given_as = f"{args.findings_file} (recorded as {file})" if args.findings_file != file else file
                    cancel = f"collect_run_summary.py record {args.spec_dir} cancelled --stage {stage} --agent {agent}"
                    stop(f"begin: {given_as} is already named by an open start of {stage} {agent}"
                         f"{' ' + task if task else ''}; if that agent never returned, run: "
                         f"{cancel}{' --task ' + task if task else ''}")
    note_close_review(args)
    add_event(args.spec_dir, "start", values)
    print(f"begin: {where(args)} recorded; budget pass ({shown})")
    return 0


def finish(args, counts, file=None, read=None):
    """Record the return of one agent run, with its findings counts and the file read when it has them; return the
    line to print."""
    values = given(args)
    values["findings_file"], values["read"] = None, read
    if counts:
        values["blocking"], values["non_blocking"] = counts
    add_event(args.spec_dir, "agent", values)
    line = f"{where(args)} recorded"
    if counts:
        line += f" (findings: {counts[0]} blocking, {counts[1]} non-blocking)"
        line += f"; read {file}" if counts[0] and file else "; nothing blocking, the file need not be read"
    return line


def amend(args):
    """Mark the latest recorded return of a stage, agent and task as a wrong report, after your own check showed it."""
    with log_lock(args.spec_dir):  # no append may land between the read and the rewrite of the whole log
        events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
        mine = [event for event in events if event["kind"] == "agent" and all(
            event.get(name) == getattr(args, name) for name in ("stage", "agent", "task"))]
        if not mine:
            print(f"end: REFUSED, no recorded return of {where(args)} to amend")
            return 1
        mine[-1]["wrong_report"] = True
        write_atomic(log_path(args.spec_dir), "".join(json.dumps(event, sort_keys=True) + "\n" for event in events))
    print(f"end: {where(args)}: its latest return is now a wrong report")
    return 0


def end(args):
    """Record the return of one agent run; with its findings file, check the count first and refuse a mismatch."""
    if args.amend:
        if not args.wrong_report:
            stop("--amend needs --wrong-report")
        return amend(args)
    counts, given_file = None, None
    second = return_refusal(load_or_empty(args.spec_dir), args, "end")  # a damaged log stops here
    if second and not args.findings_file:
        return print(second) or 1
    refusal = "" if args.findings_file else named_file_refusal(load_or_empty(args.spec_dir), args, "end")
    if refusal:
        return print(refusal) or 1
    if args.findings_file:
        given_file = findings_rel(args.spec_dir, findings_target(args.spec_dir, args.findings_file))
        runs = open_runs(load_or_empty(args.spec_dir)).get((str(args.stage), str(args.agent)), [])
        named = [file for task, file in runs if task == args.task]
        if given_file not in named and not recovers(args.spec_dir, given_file, named, "end"):
            stop(f"end: --findings-file {args.findings_file} is not the file begin named for {where(args)}"
                 + ("; its return is already recorded, and no start of it is open" if second else ""))
        if args.blocking is not None or args.non_blocking is not None:
            stop("end takes --findings-file or --blocking and --non-blocking, not both")
        if args.tokens is None:
            args.tokens = usage_tokens(load_or_empty(args.spec_dir), args.stage, args.agent, given_file)
        file_text = read_text(args.findings_file)
        counts, message = check_findings(file_text, args.findings_file)
        if counts is None:
            print(message)
            again = "save the reply again, in full"
            follows = recovery(args.spec_dir, given_file)
            if follows and follows[0] == "save":
                again = f"save the reply in full as {follows[1]}, which end takes"
            elif follows:
                again = f"end takes {follows[1]}, the round saved whole after it"
            print(f"end: REFUSED, nothing recorded for {where(args)}; {again}, then end again")
            return 1
        import agent_seal_review  # here: only a findings file is held to a seal
        unsealed = agent_seal_review.saved_refusal(args.spec_dir, args.agent, args.findings_file, file_text)
        if unsealed:
            print(f"end: REFUSED, nothing recorded for {where(args)}: {unsealed}")
            return 1
    else:
        import agent_seal_review
        unsealed = agent_seal_review.typed_refusal(args.spec_dir, args.agent, args.blocking)
        if unsealed:
            print(f"end: REFUSED, nothing recorded for {where(args)}: {unsealed}")
            return 1
    print(f"end: {finish(args, counts, args.findings_file, given_file)}")
    return 0


def save_findings(args):
    """Save a stdin reply as the findings file the orchestrator named at `begin`; record nothing."""
    target = findings_target(args.spec_dir, args.file)
    reply = reply_text("save-findings", args)
    if reply is None:
        return 1
    text, notes = tidy_findings(reply.rstrip() + "\n")
    rel, named = findings_rel(args.spec_dir, target), given_paths(args.spec_dir)
    if rel not in named and not recovers(args.spec_dir, rel, named, "save"):
        print(f"save-findings: REFUSED, nothing written; {args.file} is not a path the orchestrator gave "
              "(begin --findings-file); write only the exact file you were given")
        return 1
    counts, message = check_findings(text, args.file)
    if counts is None:
        print(message)
        if notes:
            print("save-findings: the line number above is in the reply after these changes:")
            for note in notes:
                print(note)
        print("save-findings: REFUSED, nothing written; correct the line it names or the count line, then run it again")
        return 1
    import agent_seal_review  # here: only a findings file is held to a seal
    unsealed = agent_seal_review.unsaved_refusal(args.spec_dir, None, args.file, text)
    if unsealed:
        print(f"save-findings: REFUSED, nothing written: {unsealed}")
        return 1
    for note in notes:
        print(note)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        follows = recovery(args.spec_dir, rel)
        if follows and follows[0] == "save":
            print(f"save-findings: REFUSED ({args.file} exists and is cut short; it is never overwritten. Save the "
                  f"reply as {follows[1]} in the same folder: save-findings and end take it)")
            return 1
        if follows:
            print(f"save-findings: REFUSED ({args.file} exists and is cut short; {follows[1]} was saved whole after "
                  "it, and end takes that file)")
            return 1
        print(f"save-findings: REFUSED ({args.file} exists; an earlier round's file is never overwritten, "
              "name this one -round2, -round3)")
        return 1
    print(f"save-findings: saved {args.file}: findings: {counts[0]} blocking, {counts[1]} non-blocking")
    closed = close_saved(args.spec_dir, rel, counts)
    if closed:
        print(f"save-findings: {closed}")
    return 0


EVIDENCE_ITEM = re.compile(r"\d+\. (\S.*)")


def save_evidence(args):
    """Save a lister's reply as yagni-evidence.md: items renumbered, every line escaped, never through a link."""
    def esc(line):
        """Return a line with control characters and a comment opener escaped."""
        return shown(line).replace("<!--", "\\x3c!--")
    items, notes, noted = [], [], False
    reply = reply_text("save-evidence", args)
    if reply is None:
        return 1
    for line in file_lines(reply):
        line = line.strip()
        noted = noted or line.startswith("## Not checked")
        if noted and line.startswith("- "):
            notes.append(esc(line))
        elif not noted and EVIDENCE_ITEM.fullmatch(line):
            items.append(esc(EVIDENCE_ITEM.fullmatch(line).group(1)))
    out = ["# Diff evidence", "", "Tier B evidence: a reviewer answers each item with `fix` or `keep: <reason>`. "
           "This list decides nothing.", ""]
    out += [f"{number}. {item}" for number, item in enumerate(items, 1)] or ["0 items listed by the shapes below."]
    text = "\n".join([*out, "", "## Not checked", "", *notes]) + "\n"
    target = os.path.join(args.spec_dir, ".run", "handoff", "branch", "yagni-evidence.md")
    if os.path.islink(target) or os.path.lexists(target) and not os.path.isfile(target):
        print(f"save-evidence: REFUSED, nothing written; {target} is not a regular file")
        return 1
    os.makedirs(os.path.dirname(target), exist_ok=True)
    write_atomic(target, text)
    print(f"save-evidence: {len(items)} items listed")
    return 0
