"""The send-back, recheck and triage commands of collect_run_summary."""
import hashlib
import os

from collect_run_summary_findings import (
    COUNT_LINE,
    EVIDENCE_MARK,
    REVIEW_FILE,
    SECURITY_WORD,
    WITHDRAWN_ROW,
    blocking_lines,
    digest,
    file_lines,
    findings_rel,
    inside_handoff,
    plain_count_line,
)
from collect_run_summary_log import add_event, load_or_empty
from collect_run_summary_record import pack_item_refusal
from loop_md import read_text


def reply_refusal(args, events, reply_rel, answered):
    """Return why the reply is not a real reviewer run after the send-back, or '' when the run log shows one."""
    ends = []
    for i, event in enumerate(events):
        if (event["kind"] == "start" and event.get("findings_file") == reply_rel
                and event.get("agent") == "reviewer-agent" and event.get("task") == args.task):
            ends += [j for j in range(i + 1, len(events)) if events[j]["kind"] == "agent"
                     and all(events[j].get(name) == event.get(name) for name in ("stage", "agent", "task"))][:1]
    if not ends:
        return f"the run log has no begin and end of the reviewer agent for {args.task} that saved {reply_rel}"
    end = max(ends)
    sent = {line for i, event in enumerate(events) if event["kind"] == "send-back" and event["task"] == args.task
            and i < end for line in event.get("lines", [])}
    unsent = [line for line in answered if hashlib.sha1(line.encode()).hexdigest() not in sent]
    if unsent:
        return f"no send-back recorded before the reviewer's end for: {unsent[0][:80]!r}"
    return ""


def split_reply(line):
    """Return (original line, evidence, withdrawn) for a reply line; evidence is '' when it carries none."""
    row = WITHDRAWN_ROW.match(line)
    if row:
        return row.group(1), "", True
    head, _, evidence = line.partition(EVIDENCE_MARK)
    return head.strip(), evidence.strip(), False


def recheck(args):
    """Check a reviewer's reply to blocking findings sent back once, then record how many it withdrew or kept."""
    for label, path in (("findings", args.findings), ("reply", args.reply)):
        if not REVIEW_FILE.fullmatch(os.path.basename(path)):
            print(f"recheck: REFUSED, nothing recorded (--{label} {os.path.basename(path)} is not a general reviewer "
                  "findings file, findings-review*.md; only those findings are ever withdrawn)")
            return 1
        if not inside_handoff(args.spec_dir, path):
            print(f"recheck: REFUSED, nothing recorded (--{label} {path} is not under {args.spec_dir}/.run/handoff, "
                  "where the findings files of this run are saved)")
            return 1
    refusal = pack_item_refusal(args)
    if refusal:
        print(f"recheck: REFUSED, nothing recorded ({refusal})")
        return 1
    original = blocking_lines(read_text(args.findings))
    events = load_or_empty(args.spec_dir)
    done = {line for event in events if event["kind"] == "recheck" and event["task"] == args.task
            for line in event.get("lines", [])}
    withdrawn, stood = [], []
    for number, raw in enumerate(file_lines(plain_count_line(read_text(args.reply))), 1):
        line = raw.strip()
        if not line or COUNT_LINE.match(line):
            continue
        text, evidence, is_withdrawn = split_reply(line)
        match = text if text in original else None
        if match is None or (not is_withdrawn and not evidence):
            print(f"recheck: REFUSED, nothing recorded (reply line {number} is neither 'withdrawn: ' plus a blocking "
                  f"line of {args.findings}, whole, nor that line whole, then '{EVIDENCE_MARK.strip()} ' and "
                  f"your evidence: {line[:80]!r})")
            return 1
        if SECURITY_WORD.search(match):
            print(f"recheck: REFUSED, nothing recorded (reply line {number} answers a security finding)")
            return 1
        if hashlib.sha1(match.encode()).hexdigest() in done or match in withdrawn + stood:
            print(f"recheck: REFUSED, nothing recorded (reply line {number}: that finding was already answered once)")
            return 1
        (withdrawn if is_withdrawn else stood).append(match)
    if not withdrawn and not stood:
        print("recheck: REFUSED, nothing recorded (the reply answers no finding; the findings stay routed)")
        return 1
    answered = withdrawn + stood
    reply_rel = findings_rel(args.spec_dir, os.path.realpath(args.reply))
    refusal = reply_refusal(args, events, reply_rel, answered)
    if refusal:
        print(f"recheck: REFUSED, nothing recorded ({refusal})")
        return 1
    add_event(args.spec_dir, "recheck", {
        "task": args.task, "sent_back": len(answered), "withdrawn": len(withdrawn), "stood": len(stood),
        "reply": reply_rel, "lines": [digest(line) for line in answered],
        "withdrawn_lines": [digest(line) for line in withdrawn], "pack_item": args.pack_item})
    print(f"recheck: recorded {len(withdrawn)} withdrawn, {len(stood)} stood; an unanswered finding stays routed")
    return 0


def send_back(args):
    """Record the blocking findings sent back to their reviewer, before the reviewer's reply exists."""
    if not REVIEW_FILE.fullmatch(os.path.basename(args.findings)):
        print("send-back: REFUSED, nothing recorded (only findings-review*.md findings are sent back)")
        return 1
    if not inside_handoff(args.spec_dir, args.findings):
        print(f"send-back: REFUSED, nothing recorded (--findings {args.findings} is not under "
              f"{args.spec_dir}/.run/handoff, where the findings files of this run are saved)")
        return 1
    rows = blocking_lines(read_text(args.findings))
    events = load_or_empty(args.spec_dir)
    earlier = {line for event in events if event["kind"] == "send-back" and event["task"] == args.task
               for line in event["lines"]}
    chosen = []
    for number in args.row:
        if not 1 <= number <= len(rows):
            print(f"send-back: REFUSED, nothing recorded ({args.findings} has {len(rows)} blocking row(s), "
                  f"not {number})")
            return 1
        chosen.append(rows[number - 1])
    hashes = [hashlib.sha1(line.encode()).hexdigest() for line in chosen]
    if any(SECURITY_WORD.search(line) for line in chosen) or len(set(hashes)) != len(hashes) or earlier & set(hashes):
        print("send-back: REFUSED, nothing recorded (a security finding, a repeated row, "
              "or a row already sent back once)")
        return 1
    add_event(args.spec_dir, "send-back", {"task": args.task, "sent_back": len(hashes), "lines": hashes})
    print(f"send-back: recorded {len(hashes)} finding(s) for {args.task}")
    return 0


def triage(args):
    """Count the verdict lines of the branch review's triage.md and record the counts."""
    said = [line.strip() for line in read_text(os.path.join(args.spec_dir, ".run", "handoff", "branch", "triage.md"))
            .splitlines() if line.strip()]
    fix = sum(1 for line in said if line.lower().startswith("fix"))
    add_event(args.spec_dir, "triage", {"total": len(said), "fix": fix, "leave": len(said) - fix})
    print(f"triage: recorded {len(said)} verdict(s): {fix} fix before merge, {len(said) - fix} leave")
    return 0
