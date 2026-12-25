"""Render the run summary's task rows, refusal table, duplicate findings and verdict from the records; no agent."""
import os
import re

from collect_run_summary_findings import FINDING_ROW
from loop_git_text import numstat_rows
from loop_md import read, read_text, shown

UNKNOWN = "unknown"
TABLE_ROW = re.compile(r"^\|")
TESTISH = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|"
                     r"(^|/)(test_[^/]*|[^/]*_test\.[^/]*|[^/]*\.(test|spec)\.[^/]*)$")
HASH = re.compile(r"^[0-9a-f]{7,64}$")


def numstat(repo, commits):
    """Return (code added, code removed, test added, test removed) over the commits, or None when git cannot say."""
    totals = [0, 0, 0, 0]
    for commit in commits:
        if not HASH.match(str(commit)):
            return None
        lines = numstat_rows(repo, commit)
        if lines is None:
            return None
        for line in lines:
            added, _, rest = line.partition("\t")
            removed, _, path = rest.partition("\t")
            if added.isdigit() and removed.isdigit():
                at = 2 if TESTISH.search(path.replace("\\", "/")) else 0
                totals[at] += int(added)
                totals[at + 1] += int(removed)
    return tuple(totals)


def task_rows(events, repo):
    """Return one table row per task: its last `task` event, its fix rounds and commits; unknown where unrecorded."""
    last = {}
    for event in events:
        if event["kind"] == "task":
            last[event["task"]] = event
    rounds = {}
    for event in events:
        if event["kind"] == "fix-round" and event.get("task"):
            rounds[event["task"]] = rounds.get(event["task"], 0) + 1
    loose = any(e["kind"] == "fix-round" and not e.get("task") for e in events)
    rows = []
    for name, event in sorted(last.items()):
        commits = [str(c) for c in event.get("commit") or []]
        stat = numstat(repo, commits) if commits else None
        code, tests = ((f"+{stat[0]} / -{stat[1]}", f"+{stat[2]} / -{stat[3]}") if stat else (UNKNOWN, UNKNOWN))
        cells = [name, shown(event["path"]), f"{event['declared']} / {event['actual']}", code, tests,
                 UNKNOWN if loose else str(rounds.get(name, 0)), ", ".join(commits) or UNKNOWN]
        rows.append("| " + " | ".join(cells) + " |")
    return rows


def refusal_rows(events):
    """Return one row per distinct (policy, agent, where) of `refusal` events."""
    groups = {}
    for event in events:
        if event["kind"] == "refusal":
            groups.setdefault((event["policy"], event["agent"], event["where"]), []).append(event)
    rows = []
    for (policy, agent, where), found in groups.items():
        rounds = sum(e.get("rounds") or 0 for e in found)
        person = sum(1 for e in found if e.get("needed_person"))
        rows.append(f"| {shown(policy)} | {len(found)} | {shown(agent)} | {shown(where)} | {rounds} | "
                    + (f"yes ({person})" if person else "no") + " |")
    return rows


def findings_rows(spec_dir, name):
    """Return the `path:line` of each finding row in one findings file under .run/handoff, [] when unreadable."""
    base = os.path.realpath(os.path.join(spec_dir, ".run", "handoff"))
    path = os.path.realpath(os.path.join(spec_dir, name))
    if not path.startswith(base + os.sep) or not os.path.isfile(path):
        return []
    found = []
    for line in read_text(path).splitlines():
        if FINDING_ROW.match(line.strip()):
            body = re.sub(r"^(?:[-*]\s+)?\**(?:non-)?blocking\**\s*:\**\s*", "", line.strip(), flags=re.IGNORECASE)
            place = re.match(r"(?:\[[^\]]*\]\s*)?`?([^\s:`]+:\d+)", body)
            if place:
                found.append(re.sub(r"^\./", "", place.group(1)).replace("\\", "/"))
    return found


def duplicate_lines(spec_dir, events, unread=()):
    """Return the Duplicate findings lines: rows two or more agents raised on one path and line, else `none`. A file
    in unread (a run with no end names it) is not read."""
    seen = {}
    for event in events:
        if event["kind"] == "start" and event.get("findings_file") and event["findings_file"] not in unread:
            for place in findings_rows(spec_dir, event["findings_file"]):
                seen.setdefault(place, [])
                if event["agent"] not in seen[place]:
                    seen[place].append(event["agent"])
    dupes = [f"  - {place}: {' + '.join(agents)}" for place, agents in seen.items() if len(agents) > 1]
    if not dupes:
        return ["- Duplicate findings: none"]
    return ["- Duplicate findings (one row per file and line; the counts above stay per agent):", *dupes]


def verdict_line(spec_dir):
    """Return the Verify line from verify.md's result column, or unknown when there is no readable record."""
    path = os.path.join(spec_dir, "verify.md")
    if not os.path.isfile(path):
        return f"- Verify: {UNKNOWN} (no verify.md)"
    try:
        text = read_text(path)
    except (OSError, SystemExit):
        return f"- Verify: {UNKNOWN} (verify.md cannot be read)"
    results = [m.group(1).lower() for line in text.splitlines() if re.match(r"^\| R\d+ \|", line)
               for m in [re.search(r"\|\s*(pass|fail|cannot tell)\s*\|", line, re.IGNORECASE)] if m]
    if not results:
        return f"- Verify: {UNKNOWN} (verify.md lists no requirement result)"
    commit = re.search(r"Commit verified: ([0-9a-f]{40})", text)
    word = "pass" if all(r == "pass" for r in results) else "not passed"
    return (f"- Verify: {word} · {results.count('pass')} pass, {results.count('fail')} fail, "
            f"{results.count('cannot tell')} cannot tell · commit {commit.group(1)[:7] if commit else UNKNOWN}")


def tests_line(events):
    """Return the Tests line: how many locked tests have a recorded red run, or unknown."""
    reds = [e for e in events if e["kind"] == "red"]
    if not reds:
        return f"- Tests: {UNKNOWN} (no red run recorded)"
    return f"- Tests: {len(reds)} locked test(s) with a recorded red run"


def replace_table(lines, header, rows):
    """Return the lines with the data rows under the table whose header starts with `header` set to rows."""
    at = next((i for i, line in enumerate(lines) if line.startswith(header)), None)
    if at is None:
        return lines
    start = at + 2
    end = start
    while end < len(lines) and TABLE_ROW.match(lines[end]):
        end += 1
    return lines[:start] + rows + lines[end:]


def review_lines(spec_dir, head):
    """Return (the summary's lines on the reviewers' blocking rows, how many are open or unreadable)."""
    import open_findings  # here: it imports collect_run_summary, which imports this module
    try:
        left, taken, broken = open_findings.split_rows(spec_dir, head)
    except (OSError, ValueError, TypeError, KeyError, SystemExit):
        return ["- Open blocking findings: unknown (the findings could not be read)"], 1
    lines = []
    if left or broken:
        lines.append("- Open blocking findings (not fixed and not accepted by a person):")
        lines += [f"  - {ident} {file}: {shown(row)[:200]}" for ident, row, file in left]
        lines += [f"  - {why}" for why in broken]
    if taken:
        lines.append("- Blocking findings a person accepted:")
        lines += [f"  - {ident} {file}: {shown(row)[:200]}" for ident, row, file in taken]
    return lines, len(left) + len(broken)


def head_of(repo):
    """Return the full commit id the repository is at, or None when git cannot say."""
    try:
        done = read(repo, "rev-parse", "HEAD")
    except SystemExit:
        return None
    found = done.stdout.decode("utf-8", "replace").strip()
    return found if done.returncode == 0 and HASH.match(found) else None


def render_rest(text, events, spec_dir, repo, open_agents=(), open_files=()):
    """Return the text with the task rows, refusal table, Duplicate findings, Tests and Verify lines rendered."""
    lines = text.splitlines()
    lines = replace_table(lines, "| Task |", task_rows(events, repo))
    lines = replace_table(lines, "| Policy |", refusal_rows(events))
    out, dupes, inside = [], False, False
    findings_block = False
    for line in lines:
        if line.startswith(("- Open blocking findings", "- Blocking findings a person accepted")):
            findings_block = True
            continue
        if findings_block and line.startswith("  - "):
            continue
        findings_block = False
        if line.startswith("- Duplicate findings"):
            dupes, inside = True, True
            out.extend(duplicate_lines(spec_dir, events, open_files))
        elif inside and line.startswith("  - "):
            continue
        elif line.startswith(("- Tests:", "- Verify:")):
            inside = False
        else:
            inside = False
            out.append(line)
    verdict = (f"- Verify: {UNKNOWN} (a verifier run has no end)" if "verifier-agent" in open_agents
               else verdict_line(spec_dir))
    said, open_count = review_lines(spec_dir, head_of(repo))
    if open_count and verdict.startswith("- Verify: pass"):
        verdict = verdict.replace("- Verify: pass", f"- Verify: not passed ({open_count} open blocking finding(s))", 1)
    out.extend([tests_line(events), verdict, *said])
    if not dupes:
        out.extend(duplicate_lines(spec_dir, events, open_files))
    return "\n".join(out) + "\n"


def feature_name(spec_dir):
    """Return the progress heading's name: the folder's name when a split.md is above it, else its leading number."""
    folder = os.path.abspath(spec_dir.rstrip("/" + os.sep))
    name = os.path.basename(folder)
    if os.path.isfile(os.path.join(os.path.dirname(folder), "split.md")):
        return name
    number = re.match(r"\d+", name)
    return number.group(0) if number else "[feature]"


def plan_tasks(spec_dir):
    """Return (task ID, After, path word) for each task heading of plan.md in order, with unknown where plan.md is
    silent; [] when plan.md cannot be read."""
    path = os.path.join(spec_dir, "plan.md")
    if not os.path.isfile(path):
        return []
    try:
        text = read_text(path)
    except (OSError, SystemExit):
        return []
    found = []
    for block in re.split(r"(?m)^(?=### T\d+)", text)[1:]:
        name = re.match(r"### (T\d+)", block).group(1)
        after = re.search(r"After:[ \t]*([^·\n<]*?)[ \t]*(?:<!--|·|\n|$)", block)
        size = re.search(r"→\s*\[?(small|full)\b", block)
        found.append((name, after.group(1).strip() or "none" if after else UNKNOWN, size.group(1) if size else UNKNOWN))
    return found


def task_state(name, events, old):
    """Return (state, commits, rounds) of a task: done with its commits when a `task` event is logged, else its
    last state in the file already there, else not-started."""
    done = [e for e in events if e["kind"] == "task" and e["task"] == name]
    rounds = sum(1 for e in events if e["kind"] == "fix-round" and e.get("task") == name)
    if done:
        return "done", ", ".join(str(c)[:7] for c in done[-1].get("commit") or []), str(rounds) if rounds else ""
    return (old[2] if old else "not-started"), (old[3] if old else ""), (str(rounds) if rounds else "")


def render_progress(args, events, fields, busy, tasks):
    """Return the lines of progress.md above `Ruled out:`, rendered from the log, plan.md and the old file.

    A status the caller gives (--state, --cycle, ...) wins, then the file's old value, else `unknown`."""
    def pick(given, field, default=UNKNOWN):
        """Return the given value, else the old file's, else the default."""
        return given or fields.get(field) or default

    staged = [e["stage"] for e in events if e.get("stage")]
    verifies = sum(1 for e in events if e["kind"] == "agent" and e.get("agent") == "verifier-agent")
    cycle = f"{verifies} of 2" if verifies else UNKNOWN
    rows = []
    for name, after, path in plan_tasks(args.spec_dir):
        state, commit, rounds = task_state(name, events, tasks.get(name))
        rows.append(f"| {name} | {after} | {path} | {state} | {commit} | {rounds} | |")
    cycle_text = pick(args.set_cycle, "Build↔verify cycle", cycle)
    return [
        f"# Progress {feature_name(args.spec_dir)}", "",
        "- Production repo: unknown · Branch: unknown · Head commit: unknown · Pushed: unknown",
        f"- Stage: {args.stage or (staged[-1] if staged else pick(None, 'Stage'))} · "
        f"State: {pick(args.set_state, 'State')} · Build↔verify cycle: {cycle_text}",
        f"- Verification: {pick(args.set_verification, 'Verification')} · Pull request: "
        f"{pick(args.set_pull_request, 'Pull request')} · Merge policy: {pick(args.set_merge_policy, 'Merge policy')}",
        f"- In progress: {args.set_in_progress or busy or UNKNOWN}", "",
        "| Task | After | Path | State | Commit | Rounds | Notes |", "| --- | --- | --- | --- | --- | --- | --- |",
        *rows, "", "States: not-started · in-progress · done · failed · blocked",
    ]


def render_file(args):
    """Write progress.md above its Ruled out: block from the run log, plan.md and the status the caller gives."""
    from collect_run_summary_budget import read_or_empty
    from collect_run_summary_log import load, log_path
    from collect_run_summary_progress import RULED_OUT, cut_block, progress_path, read_progress
    from loop_md import write_atomic
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    fields, busy, tasks = read_progress(args.spec_dir)
    block, after = cut_block(read_or_empty(progress_path(args.spec_dir)).splitlines())[1:]
    os.makedirs(os.path.dirname(progress_path(args.spec_dir)), exist_ok=True)
    lines = render_progress(args, events, fields, busy, tasks)
    tail = ["", RULED_OUT, *(block or ["none"]), *(["", *after] if after else [])]
    write_atomic(progress_path(args.spec_dir), "\n".join(lines + tail) + "\n")
