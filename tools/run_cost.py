"""Print what one finished run cost, per completed change, from its records; a figure not in them is `unmeasured`.

Usage: python3 tools/run_cost.py SPEC_DIR [SPEC_DIR ...] [--transcript FILE ...] [--session-result FILE ...]
       [--repo DIR] [--suite-command TEXT] [--json]

It reads, and changes nothing: SPEC_DIR/.run/run-log.jsonl, SPEC_DIR/run-summary.md (collect_run_summary.py write),
SPEC_DIR/verify.md, the Git repository given by --repo, host transcripts (Claude Code .jsonl) and session results
(the JSON `claude -p --output-format json` prints). Never estimated: a field whose record is missing is `unmeasured`.
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

U = "unmeasured"
FIELDS = ("named_sessions", "unnamed_sessions", "orchestrator_turns", "retries", "resumes", "wall_clock_seconds",
          "tokens", "cost_usd", "full_suite_runs", "files_read_distinct", "files_read_repeat", "human_prompts",
          "approvals", "false_refusals", "commits_in_git", "completed")
VERDICT = re.compile(r"\|\s*(pass|fail|cannot tell)\s*\|")
RESULT = re.compile(r"^- Result: (.*?) · Started ", re.MULTILINE)
PR = re.compile(r"^(?:merged|PR open) #\d+(?:, .*)?$")  # the quick path adds its policy and the commit


def events_of(spec):
    """Return the run log's events (bad lines skipped), or None when the log is missing or empty."""
    try:
        lines = (Path(spec) / ".run" / "run-log.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    found = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("kind"), str):
            found.append(event)
    return found or None


def seconds_between(events):
    """Return the seconds from the first to the last event's time, or unmeasured with fewer than two times."""
    stamps = []
    for event in events:
        try:
            stamps.append(datetime.fromisoformat(str(event.get("time")).replace("Z", "+00:00")).timestamp())
        except ValueError:
            continue
    return round(max(stamps) - min(stamps), 3) if len(stamps) > 1 else U


def rows_of(path):
    """Return a transcript's rows (bad lines skipped), or None when the file cannot be read."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def blocks(row):
    """Return the content blocks of a transcript row: a plain string is one text block."""
    content = (row.get("message") or {}).get("content") if isinstance(row.get("message"), dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [block for block in content or [] if isinstance(block, dict)]


def first_of(ident, seen):
    """Say whether this is the first time an id is met, and note it; anything without a text id is always new."""
    if not isinstance(ident, str):
        return True
    new = ident not in seen
    seen.add(ident)
    return new


def from_transcripts(paths, suite):
    """Return the figures a host transcript holds; all unmeasured when none was given or none could be read."""
    out = dict.fromkeys(("unnamed_sessions", "orchestrator_turns", "resumes", "full_suite_runs", "files_read_distinct",
                         "files_read_repeat", "human_prompts"), U)
    loaded = [rows for rows in map(rows_of, paths) if rows is not None]
    if not loaded:
        return out
    written, calls = set(), set()  # a transcript can hold a row (uuid) or a tool call (id) more than once
    rows = [row for each in loaded for row in each if first_of(row.get("uuid"), written)]
    reads, turns, humans, unnamed, suites = [], 0, 0, 0, 0
    for row in rows:
        side = bool(row.get("isSidechain"))
        for block in blocks(row):
            use = block.get("type") == "tool_use" and first_of(block.get("id"), calls)
            name, call = block.get("name"), block.get("input") if isinstance(block.get("input"), dict) else {}
            if use and name == "Read" and isinstance(call.get("file_path"), str):
                reads.append(call["file_path"])
            if use and name in ("Agent", "Task") and not call.get("subagent_type"):
                unnamed += 1
            if use and name == "Bash" and suite and suite in str(call.get("command")):
                suites += 1
        if row.get("type") == "assistant" and not side:
            turns += 1
        kinds = {block.get("type") for block in blocks(row)}
        if row.get("type") == "user" and not side and not row.get("isMeta") and kinds == {"text"}:
            humans += 1
    sessions = {row.get("sessionId") for row in rows if row.get("sessionId")}
    out.update(unnamed_sessions=unnamed, orchestrator_turns=turns, human_prompts=humans,
               files_read_distinct=len(set(reads)), files_read_repeat=len(reads) - len(set(reads)),
               resumes=len(sessions) - 1 if sessions else U, full_suite_runs=suites if suite else U)
    return out


def usd_of(paths):
    """Return the summed total_cost_usd of session results, or unmeasured when none holds one."""
    costs = []
    for path in paths:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and isinstance(item.get("total_cost_usd"), (int, float)):
                costs.append(item["total_cost_usd"])
    return round(sum(costs), 6) if costs else U


def commits_in(events, repo):
    """Return how many of the commits the task events name exist in the repository, or unmeasured."""
    named = [sha for event in events or [] if event["kind"] == "task" for sha in event.get("commit") or []]
    if not repo or not named:
        return U
    def has(sha):
        return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"],
                              capture_output=True, check=False).returncode == 0
    return sum(1 for sha in dict.fromkeys(named) if has(sha))


def completed(spec):
    """Return yes when the summary's Result is a PR (open or merged) and verify.md has only passing results; else no
    (a stopped run or a failing result), or unmeasured when either record is missing."""
    try:
        summary = (Path(spec) / "run-summary.md").read_text(encoding="utf-8")
        verify = (Path(spec) / "verify.md").read_text(encoding="utf-8")
    except OSError:
        return U
    result, verdicts = RESULT.search(summary), VERDICT.findall(verify)
    if not result or not verdicts or result.group(1).startswith("["):
        return U
    return "yes" if PR.match(result.group(1)) and set(verdicts) == {"pass"} else "no"


def figures(spec, args):
    """Return the figures of one completed change, one entry per field."""
    events = events_of(spec)
    out = dict.fromkeys(FIELDS, U)
    out.update(from_transcripts(args.transcript, args.suite_command))
    if events is not None:
        starts = [event for event in events if event["kind"] == "start" and event.get("agent")]
        tokens = [event["tokens"] for event in events if event["kind"] == "agent" and type(event.get("tokens")) is int]
        out.update(named_sessions=len(starts), retries=sum(1 for event in events if event["kind"] == "fix-round"),
                   wall_clock_seconds=seconds_between(events), tokens=sum(tokens) if tokens else U,
                   approvals=sum(event.get("count") or 1 for event in events if event["kind"] == "question")
                   + sum(1 for event in events if event["kind"] == "refusal" and event.get("needed_person")))
    out.update(cost_usd=usd_of(args.session_result), commits_in_git=commits_in(events, args.repo),
               completed=completed(spec))
    return out


def main(argv=None):
    """Print the figures of each spec folder; exit 0, or 2 when a folder is not one."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec_dir", nargs="+", help="a spec folder (the one holding .run/run-log.jsonl)")
    parser.add_argument("--transcript", action="append", default=[], help="a host transcript (.jsonl); repeat")
    parser.add_argument("--session-result", action="append", default=[], help="a `claude -p` JSON result; repeat")
    parser.add_argument("--repo", help="the production repository, to check the commits the log names")
    parser.add_argument("--suite-command", help="the full-suite command text, to count its runs in a transcript")
    parser.add_argument("--json", action="store_true", help="print one JSON object per change")
    args = parser.parse_args(argv)
    for spec in args.spec_dir:
        if not Path(spec).is_dir():
            print(f"run_cost: {spec} is not a folder", file=sys.stderr)
            return 2
    for spec in args.spec_dir:
        found = figures(spec, args)
        if args.json:
            print(json.dumps({"change": Path(spec).name, **found}, sort_keys=True))
        else:
            print(f"change: {Path(spec).name}")
            print("".join(f"  {name}: {found[name]}\n" for name in FIELDS), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
