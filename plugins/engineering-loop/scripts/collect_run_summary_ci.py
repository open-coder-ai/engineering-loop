"""The CI and Verify lines of the run summary: never `passed` unless the caller says a CI run passed."""
import os
import re

from loop_md import read_text
from verify_record_stale import red_commands

LINE = "- CI:"
STATES = ("passed", "failed", "not-run", "unknown")
CLAIMS_PASS = re.compile(r"\b(?:pass(?:ed|ing)?|green|success(?:ful)?)\b", re.IGNORECASE)
NOT_CONFIRMED = "CI unknown, not confirmed passing"
TAIL = re.compile(r"( · Left open \(non-blocking\):.*)$")


def verdict_line(spec_dir):
    """Return the Verify line from verify.md's result column, or unknown when there is no readable record."""
    path = os.path.join(spec_dir, "verify.md")
    if not os.path.isfile(path):
        return f"- Verify: unknown (no verify.md)"
    try:
        text = read_text(path)
    except (OSError, SystemExit):
        return f"- Verify: unknown (verify.md cannot be read)"
    results = [m.group(1).lower() for line in text.splitlines() if re.match(r"^\| R\d+ \|", line)
               for m in [re.search(r"\|\s*(pass|fail|cannot tell)\s*\|", line, re.IGNORECASE)] if m]
    if not results:
        return f"- Verify: unknown (verify.md lists no requirement result)"
    commit = re.search(r"Commit verified: ([0-9a-f]{40})", text)
    word = "pass" if all(r == "pass" for r in results) else "not passed"
    if word == "pass" and red_commands(spec_dir, text):
        word = "not passed (its Commands table reports a failure)"
    return (f"- Verify: {word} · {results.count('pass')} pass, {results.count('fail')} fail, "
            f"{results.count('cannot tell')} cannot tell · commit {commit.group(1)[:7] if commit else 'unknown'}")


def ci_text(state, detail):
    """Return the words of a CI line for a state (passed, failed, not-run, unknown) and the caller's detail."""
    more = f" ({detail})" if detail else ""
    return {"passed": f"passed{more}", "failed": f"failed{more}",
            "not-run": f"not running{more}; verification relies on local checks only",
            "unknown": f"unknown, not confirmed passing{more}"}[state]


def with_ci_line(text, state, detail):
    """Return the summary text with its CI line set from the state the caller gave, as ship's CI watch or the
    preflight's CI check (5) reported it. With no state, a line that claims a pass is replaced by `unknown`, since a
    pass is a fact the caller must name; any other line, and the template's brackets, stay as written."""
    lines, found = text.splitlines(), False
    for number, line in enumerate(lines):
        if not line.startswith(LINE):
            continue
        found = True
        tail = TAIL.search(line)
        suffix = tail.group(1) if tail else ""
        if state:
            lines[number] = f"{LINE} {ci_text(state, detail)}{suffix}"
        elif CLAIMS_PASS.search(TAIL.sub("", line)) and "not confirmed" not in line:
            lines[number] = f"{LINE} {ci_text('unknown', 'the summary named no CI result')}{suffix}"
    if state and not found:
        lines.append(f"{LINE} {ci_text(state, detail)}")
    return "\n".join(lines) + "\n"
