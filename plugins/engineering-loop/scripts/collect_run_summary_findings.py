"""Findings files of collect_run_summary: the count check, the round names and recovery."""
import hashlib
import os
import re

from collect_run_summary_log import load, log_path
from collect_run_summary_shapes import (
    COUNT_LINE,
    COUNTED_LINE,
    FINDING_ROW,
    HIDDEN_ROW,
    LABEL_WORD,
    LINE_END,
    NONE_BUT,
    NONE_LINE,
    PLANNER_LINE,
    WITHDRAWN_ROW,
    plain_letters,
    read_shapes,
)
from loop_md import read_text, stop

# a count line in backticks, which findings-format.md says it has none of: save-findings takes them off
MARKED_COUNT_LINE = re.compile(r"^`(findings: \d+ blocking, \d+ non-blocking)`(\.?)$")
# a `counted:` line in the shape "N of M refused"; any other shape (forms held, "unmeasured") names no N to enforce
REFUSED_COUNT = re.compile(r"^counted:\s*(\d+)\s+of\s+\d+\s+refused\b", re.IGNORECASE)
EVIDENCE_MARK = " || evidence: "
REVIEW_FILE = re.compile(r"findings-review(?:-recheck)?(?:-round\d+)?\.md")
SECURITY_WORD = re.compile(r"\bsecurity\b", re.IGNORECASE)


# a blocking row's mark, [behaviour] or [other] (US spelling too), straight after its label


MARK = re.compile(r"^(?:[-*]\s+)?\**blocking\**\s*:\**\s*\**\[\s*(behaviou?r|other)\s*\]\**\s*\S", re.IGNORECASE)


def handoff_base(spec_dir):
    """Return the folder findings files live in, `.run/handoff` under the real spec folder, or '' when the folder, its
    `.run` or the spec folder's own path holds a symbolic link there that would move it elsewhere."""
    base = os.path.join(os.path.realpath(spec_dir), ".run", "handoff")
    return base if os.path.normcase(os.path.realpath(base)) == os.path.normcase(base) else ""


def inside_handoff(spec_dir, path):
    """Say whether a path's real location is under the spec folder's `.run/handoff`, which is no link."""
    base = handoff_base(spec_dir)
    return bool(base) and os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(base + os.sep))


def from_spec(spec_dir, file):
    """Return a findings file's path as given, or under the spec folder when it starts with `.run/`: the working files
    lie there, wherever the command or the hook runs."""
    return os.path.join(spec_dir, file) if re.match(r"(?:\./)?\.run[/\\]", file) else file


def findings_target(spec_dir, file):
    """Return a findings file's real path, or stop when it is not findings-*.md under the spec folder's .run/handoff
    (a link in place of that folder moves the base with it, so it is refused, not followed)."""
    file = from_spec(spec_dir, file)
    base = os.path.join(os.path.realpath(spec_dir), ".run", "handoff")
    if not handoff_base(spec_dir):
        stop(f"save-findings writes only under {base}, which is a symbolic link or has one on its path; "
             "a person replaces it with a real folder")
    target = os.path.realpath(file)
    if not inside_handoff(spec_dir, file) or not re.fullmatch(r"findings-[\w.-]*\.md", os.path.basename(target)):
        stop(f"save-findings writes only findings-*.md under {base}, not {file}")
    return target


def findings_rel(spec_dir, target):
    """Return a findings file's path relative to the spec folder, as a start event records it."""
    return os.path.relpath(target, os.path.realpath(spec_dir)).replace(os.sep, "/")


def round_family(rel):
    """Return a findings file's path without its -roundN suffix: the name every round of one file shares."""
    return re.sub(r"-round\d+(?=\.md$)", "", rel)


def round_number(rel):
    """Return the round a findings file's name stands for: 1 without a -roundN suffix."""
    found = re.search(r"-round([1-9]\d*)\.md$", rel)
    return int(found.group(1)) if found else 1


def round_name(rel, number):
    """Return the name of round number of the findings file rel is a round of."""
    family = round_family(rel)
    return family if number == 1 else f"{family[:-len('.md')]}-round{number}.md"


def cut_file(spec_dir, rel):
    """Say whether the findings file exists and fails its own check: a reply whose save was cut short."""
    path = os.path.join(spec_dir, rel)
    if not os.path.isfile(path):
        return False
    try:
        return check_findings(read_text(path), path)[0] is None
    except UnicodeDecodeError:
        return True


def rounds_from(spec_dir, named):
    """Return the findings file named and the rounds that follow it one by one, as far as each exists."""
    if not os.path.isfile(os.path.join(spec_dir, named)):
        return []
    chain, number = [named], round_number(named) + 1
    while os.path.isfile(os.path.join(spec_dir, round_name(named, number))):
        chain.append(round_name(named, number))
        number += 1
    return chain


def recovery(spec_dir, named):
    """Return what follows a begin-named findings file whose save was cut short: ('end', the one file end takes) once
    a later round saved whole, ('save', the one name save-findings takes) while every round so far is cut, else None.
    The file end takes is the first round that passes its check, and no other."""
    chain = rounds_from(spec_dir, named)
    if not chain or chain[0] != named or not cut_file(spec_dir, named):
        return None
    for rel in chain:
        if not cut_file(spec_dir, rel):
            return ("end", rel)
    return ("save", round_name(named, round_number(chain[-1]) + 1))


def recovers(spec_dir, rel, named, what):
    """Say whether rel is the file a cut begin-named file leaves for what ('end' or 'save') among the named ones."""
    return any(recovery(spec_dir, name) == (what, rel) for name in named)


def given_paths(spec_dir):
    """Return the findings files the orchestrator named in `begin --findings-file`, relative to the spec folder."""
    events = load(spec_dir) if os.path.exists(log_path(spec_dir)) else []
    return {event["findings_file"] for event in events if event["kind"] == "start" and event.get("findings_file")}


def plain_count_line(text):
    """Return a findings text whose last line, if it is a count line in backticks (a file saved before they were
    refused), has them taken off; any other text comes back as it was."""
    lines = file_lines(text)
    last = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip()), None)
    marked = MARKED_COUNT_LINE.match(lines[last].rstrip()) if last is not None else None
    if marked:
        lines[last] = marked.group(1) + marked.group(2)
    return "\n".join(lines)


def file_lines(text):
    """Return a findings file's lines, split at line ends only; U+2028 and U+2029 stay inside their row."""
    return LINE_END.split(text)


def check_findings(text, name):
    """Return ((blocking, non-blocking), message) when the text is finding rows then its count line, and they match."""
    numbered = [(number, line.rstrip()) for number, line in enumerate(file_lines(text), 1) if line.strip()]
    counted = COUNT_LINE.match(numbered[-1][1]) if numbered else None
    if not counted:
        return None, f"findings: REFUSED ({name} does not end with the line 'findings: N blocking, M non-blocking')"
    said = {"blocking": int(counted.group(1)), "non-blocking": int(counted.group(2))}
    rows = []
    for number, line in numbered[:-1]:
        if HIDDEN_ROW.search(line):
            return None, (f"findings: REFUSED ({name} line {number} has a 'blocking:' or 'non-blocking:' label after "
                          f"a line or paragraph separator inside it; each finding goes on its own line: "
                          f"{line[:80]!r})")
        row = FINDING_ROW.match(line)
        if row:
            rows.append(row.group(1).lower())
        elif NONE_BUT.match(plain_letters(line)):
            return None, (f"findings: REFUSED ({name} line {number} is a 'none:' line that goes on with but, except, "
                          f"however or apart from); send the same reviewer: Put this in a row, or delete it: "
                          f"{line[:300]!r}")
        elif (NONE_LINE.match(line) or COUNTED_LINE.match(line)) and LABEL_WORD.search(plain_letters(line)):
            return None, (f"findings: REFUSED ({name} line {number} is a 'none:' or 'counted:' line with the word "
                          f"'blocking' in it; a finding goes on its own 'blocking:' or 'non-blocking:' row: "
                          f"{line[:80]!r})")
        elif WITHDRAWN_ROW.match(line):
            if "security" in os.path.basename(name).lower() or SECURITY_WORD.search(line):
                return None, (f"findings: REFUSED ({name} line {number} withdraws a security finding; a security "
                              f"finding is never withdrawn through this path: {line[:80]!r})")
        elif not (NONE_LINE.match(line) or COUNTED_LINE.match(line) or PLANNER_LINE.match(line)):
            return None, (f"findings: REFUSED ({name} line {number} is not a finding row ('blocking:' or "
                          f"'non-blocking:' first), a 'none:' line, a 'counted:' line or a 'planner:' line: "
                          f"{line[:80]!r}); send the same reviewer: Put this in a row, or delete it: {line[:300]!r}")
    if rows and any(NONE_LINE.match(line) for _, line in numbered[:-1]):
        return None, (f"findings: REFUSED ({name} has finding rows and a 'none:' line; 'none:' is for no findings; "
                      "delete that line, or save the reply with save-findings, which drops it)")
    found = {label: rows.count(label) for label in said}
    if found != said:
        return None, (f"findings: REFUSED ({name} has {found['blocking']} blocking and {found['non-blocking']} "
                      f"non-blocking row(s); its last line says {said['blocking']} and {said['non-blocking']})")
    refused = [line for _, line in numbered[:-1] if (m := REFUSED_COUNT.match(line)) and int(m.group(1)) > 0]
    if refused and not any((m := MARK.match(line)) and m.group(1).lower().startswith("behavi")
                           for _, line in numbered[:-1]):
        return None, (f"findings: REFUSED ({name} counts refused inputs above 0 ({refused[0][:60]!r}) and has no "
                      f"blocking [behaviour] row naming one; a control that fires on a correct change has failed)")
    return (said["blocking"], said["non-blocking"]), (
        f"findings: pass ({said['blocking']} blocking and {said['non-blocking']} non-blocking row(s) match the count)")


def tidy_findings(text):
    """Return (text, notes) for a reply being saved: other shapes read (read_shapes), a plain 'none:' line dropped
    beside finding rows, and the count line computed from the rows and appended when it is missing. A reply that needs
    none of these comes back unchanged."""
    text, shaped = read_shapes(text)
    raw = file_lines(text.rstrip())
    rows = [line for line in raw if FINDING_ROW.match(line) and not HIDDEN_ROW.search(line)]
    dropped = [number for number, line in enumerate(raw) if rows and NONE_LINE.match(line)
               and not LABEL_WORD.search(line) and not NONE_BUT.match(line) and not HIDDEN_ROW.search(line)]
    kept = [line for number, line in enumerate(raw) if number not in dropped]
    notes = [shaped] if shaped else []
    if dropped:
        notes.append(f"save-findings: dropped {len(dropped)} 'none:' line(s) beside the finding rows")
    last = next((i for i in range(len(kept) - 1, -1, -1) if kept[i].strip()), None)
    marked = MARKED_COUNT_LINE.match(kept[last].rstrip()) if last is not None else None
    if marked:
        kept[last] = marked.group(1) + marked.group(2)
        notes.append("save-findings: took the backticks off the count line (the format has none)")
    left = [line for line in kept if line.strip()]
    if left and not COUNT_LINE.match(left[-1].rstrip()) and (rows or any(NONE_LINE.match(line) for line in left)):
        blocking = sum(FINDING_ROW.match(line).group(1).lower() == "blocking" for line in rows)
        kept.append(f"findings: {blocking} blocking, {len(rows) - blocking} non-blocking")
        notes.append(f"save-findings: no count line; appended {kept[-1]}")
    if not notes:
        return text, notes
    return "\n".join(kept) + "\n", notes


def findings(args):
    """Check a saved findings file: it ends with the agent's count line and holds exactly that many labelled rows."""
    text = read_text(args.file)
    counts, message = check_findings(text, args.file)
    print(message)
    return 0 if counts else 1


def blocking_lines(text):
    """Return the 'blocking:' rows of a findings file, whole, in order."""
    rows = [(FINDING_ROW.match(line.strip()), line.strip()) for line in file_lines(text)]
    return [line for row, line in rows if row and row.group(1).lower() == "blocking" or HIDDEN_ROW.search(line)]


def digest(line):
    """Return the hash a send-back or recheck record keeps for a finding row."""
    return hashlib.sha1(line.encode()).hexdigest()
