"""Findings files of collect_run_summary: the count check, the round names and recovery."""
import hashlib
import os
import re
import unicodedata

from collect_run_summary_log import load, log_path
from loop_md import read_text, stop

LINE_END = re.compile(r"\r\n|\r|\n")
# a character str.splitlines breaks at but a findings file does not, then a row label: a row hidden inside another
HIDDEN_ROW = re.compile(r"[\v\f\x1c-\x1e\x85\u2028\u2029]\s*(?:[-*]\s+)?\**(?:non-)?blocking\**\s*:", re.IGNORECASE)
COUNT_LINE = re.compile(r"^findings: (\d+) blocking, (\d+) non-blocking\.?$")
# a count line in backticks, which findings-format.md says it has none of: save-findings takes them off
MARKED_COUNT_LINE = re.compile(r"^`(findings: \d+ blocking, \d+ non-blocking)`(\.?)$")
FINDING_ROW = re.compile(r"^(?:[-*]\s+)?\**(blocking|non-blocking)\**\s*:\**\s*\S", re.IGNORECASE)
NONE_LINE = re.compile(r"^none:\s*\S", re.IGNORECASE)
COUNTED_LINE = re.compile(r"^counted:\s*\S", re.IGNORECASE)
# a `counted:` line in the shape "N of M refused"; any other shape (forms held, "unmeasured") names no N to enforce
REFUSED_COUNT = re.compile(r"^counted:\s*(\d+)\s+of\s+\d+\s+refused\b", re.IGNORECASE)
WITHDRAWN_ROW = re.compile(r"^(?:[-*]\s+)?withdrawn:\s*(blocking:\s*\S.*)$", re.IGNORECASE)
EVIDENCE_MARK = " || evidence: "
REVIEW_FILE = re.compile(r"findings-review(?:-recheck)?(?:-round\d+)?\.md")
SECURITY_WORD = re.compile(r"\bsecurity\b", re.IGNORECASE)


# a blocking row's mark, [behaviour] or [other] (US spelling too), straight after its label


MARK = re.compile(r"^(?:[-*]\s+)?\**blocking\**\s*:\**\s*\**\[\s*(behaviou?r|other)\s*\]\**\s*\S", re.IGNORECASE)
PLANNER_LINE = re.compile(r"^planner:\s*(?:yes|no)\s*$", re.IGNORECASE)
LABEL_WORD = re.compile(r"\bblocking\b", re.IGNORECASE)
# words of a sentence that names a blocking problem
BLOCKING_WORDS = re.compile(r"blocking|blocker|\bblocks?(?:ed)? (?:the |this )?(?:merge|release|ship)|critical|severe|"
                            r"severity|vulnerab|exploit|show.?stopper|fatal|data loss|(?-i:\bP[01]\b)|"
                            r"must(?: not)?(?: be)?[ -]?(?:fix|merge|ship)|"
                            r"(?:not|n't|never)(?: be)? (?:safe|merge|ship)", re.IGNORECASE)
NO_BLOCKING = re.compile(r"^\s*(?:(?:i )?found |there (?:is|are) )?no blocking (?:findings?|issues?|problems?)"
                         r"(?: found)?\s*\.?\s*$", re.IGNORECASE)
NON_BLOCKING = re.compile(r"\bnon-blocking\b", re.IGNORECASE)
NEGATION = re.compile(r"\bnot\b|\bnever\b|n't\b", re.IGNORECASE)


def plain_letters(line):
    """Return a line as a reader sees it: compatibility forms folded, invisible characters and accents dropped."""
    return "".join(char for char in unicodedata.normalize("NFKD", line)
                   if char == "\t" or unicodedata.category(char) not in ("Cf", "Cc", "Mn", "Zl", "Zp", "Co"))


def disguised(line):
    """Say whether a line holds an invisible character or a word that mixes Latin letters with another script's."""
    if any(char != "\t" and unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp", "Co") for char in line):
        return True
    words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKD", line))
    return any(len({unicodedata.name(char, "").startswith("LATIN") for char in word
                    if not unicodedata.combining(char)}) > 1 for word in words)


def names_blocking(line):
    """Say whether a line outside a row names a blocking problem; 'non-blocking' and 'no blocking findings' do not."""
    seen = plain_letters(line)
    if NO_BLOCKING.match(seen):
        return False
    if not NEGATION.search(seen):
        seen = NON_BLOCKING.sub("", seen)
    return bool(BLOCKING_WORDS.search(seen))


def handoff_base(spec_dir):
    """Return the folder findings files live in, `.run/handoff` under the real spec folder, or '' when the folder, its
    `.run` or the spec folder's own path holds a symbolic link there that would move it elsewhere."""
    base = os.path.join(os.path.realpath(spec_dir), ".run", "handoff")
    return base if os.path.normcase(os.path.realpath(base)) == os.path.normcase(base) else ""


def inside_handoff(spec_dir, path):
    """Say whether a path's real location is under the spec folder's `.run/handoff`, which is no link."""
    base = handoff_base(spec_dir)
    return bool(base) and os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(base + os.sep))


def findings_target(spec_dir, file):
    """Return a findings file's real path, or stop when it is not findings-*.md under the spec folder's .run/handoff
    (a link in place of that folder moves the base with it, so it is refused, not followed)."""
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
                          f"{line[:80]!r})"
                          + ("; it names a blocking problem, so it goes on its own 'blocking:' row"
                             if names_blocking(line) else ""))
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


# a list marker before a row label
MARKER = re.compile(r"^\s*(?:(?:\d{1,3}[.)]|[-*+\u2022])\s+)?(?=\**(?:non-)?blocking\**\s*:)", re.IGNORECASE)
BOLD_COUNT = re.compile(r"^\s*(?:\*\*|__)?[Ff]indings:(?:\*\*|__)?\s*(\d+) blocking, (\d+) non-blocking\.?"
                        r"(?:\*\*|__)?\.?\s*$")
FENCE = re.compile(r"^ {0,3}(?:```|~~~)\s*(?:text|markdown|md)?\s*$")
# an indented line that carries on the row above it: not a list item, a fence or another kind of line
WRAPPED = re.compile(r"^[ \t]+(?!(?:[-*+\u2022>|#]|\d{1,3}[.)]|```|~~~)\s|```|~~~|(?:none|counted|planner|withdrawn|"
                     r"findings)\s*:)(\S.*)$", re.IGNORECASE)
HEADING = re.compile(r"^ {0,3}#{1,6}\s")
# a preamble line shaped like a finding: a list item, a table row, a quote, or one that names a file and line
ITEM_SHAPE = re.compile(r"^\s*(?:(?:[-*+\u2022>]|\d{1,3}[.)])\s|\|)|[\w/-]\.\w+:\d+")
# words that, in a reply with no blocking row, may describe a fault the reply then counts as none
FAULT = re.compile(r"\b(?:bug|broken|break|crash|fail|leak|inject|delet|destroy|corrupt|wrong|unsafe|reject|"
                   r"lose|lost)\w*", re.IGNORECASE)


def canonical(line):
    """Return a row or count line without its list marker or bold, any other line as it was."""
    count = BOLD_COUNT.match(line)
    if count:
        return f"findings: {count.group(1)} blocking, {count.group(2)} non-blocking"
    if FINDING_ROW.match(line):
        return line  # already in the format, a '-' or '*' bullet included
    marker = MARKER.match(line)
    return line[marker.end():] if marker else line


def known(line):
    """Say whether a line is one the findings format has, other than the count line."""
    return any(pattern.match(line) for pattern in (FINDING_ROW, NONE_LINE, COUNTED_LINE, PLANNER_LINE, WITHDRAWN_ROW))


def unfenced(lines):
    """Return the lines with one matched pair of code fences blanked; any other fence stays, to be refused."""
    at = [number for number, line in enumerate(lines) if line.lstrip().startswith(("```", "~~~"))]
    if len(at) != 2 or not all(FENCE.match(lines[number]) for number in at):
        return lines
    opened, closed = (lines[number].strip() for number in at)
    if closed != opened[:3]:
        return lines
    return ["" if number in at else line for number, line in enumerate(lines)]


def unwrapped(lines):
    """Return the lines with each indented line directly under a finding row joined to it, its own line blanked. A
    line that names a blocking problem is not joined to a non-blocking row: it stays, and the reply is refused."""
    out, row = [], None
    for line in lines:
        found = WRAPPED.match(line) if row is not None else None
        if found and not FINDING_ROW.match(canonical(line)):
            blocking = FINDING_ROW.match(out[row]).group(1).lower() == "blocking"
            if blocking or not (names_blocking(line) or disguised(line)):
                out[row] = f"{out[row].rstrip()} {found.group(1).rstrip()}"
                out.append("")
                continue
        out.append(canonical(line))
        row = len(out) - 1 if FINDING_ROW.match(out[-1]) else None
    return out


def skippable(line, no_blocking_row, counted):
    """Say whether a line before the first row is a heading or a sentence that names no finding."""
    if disguised(line) or HIDDEN_ROW.search(line) or names_blocking(line) or line.lstrip().startswith(("```", "~~~")):
        return False
    if ITEM_SHAPE.search(line) or (no_blocking_row and FAULT.search(line)):
        return False
    if HEADING.match(line):
        return True
    return counted and not COUNT_LINE.match(line.rstrip()) and not re.match(r"\s*\w+:\s*$", line)


def without_preamble(lines):
    """Return the lines with the headings and sentences before the first row blanked. A sentence goes only when the
    reply has its own count line: none is computed for a reply that held prose."""
    first = next((number for number, line in enumerate(lines) if known(line)), None)
    if first is None:
        return lines
    filled = [line for line in lines if line.strip()]
    counted = bool(filled) and bool(COUNT_LINE.match(filled[-1].rstrip()))
    no_blocking_row = not any((found := FINDING_ROW.match(line)) and found.group(1).lower() == "blocking"
                              for line in lines)
    return ["" if number < first and line.strip() and skippable(line, no_blocking_row, counted) else line
            for number, line in enumerate(lines)]


def read_shapes(text):
    """Return (text, note) for a reply: the text unchanged and note '' when no shape needed rewriting. Line numbers
    are kept: a skipped or joined line is left blank."""
    raw = LINE_END.split(text.lstrip("\ufeff").rstrip())
    lines = without_preamble(unwrapped(unfenced(raw)))
    if lines == raw and not text.startswith("\ufeff"):
        return text, ""
    changed = [f"{number}" for number, (before, after) in enumerate(zip(raw, lines), 1) if before != after]
    note = (f"save-findings: line(s) {', '.join(changed)} rewritten or skipped (heading, preamble, code fence, list "
            "marker, bold or wrapped line); read the reply file for the words left out") if changed else ""
    return "\n".join(lines).strip("\n") + "\n", note


def tidy_findings(text):
    """Return (text, notes) for a reply being saved: other shapes read (read_shapes), a plain 'none:' line dropped
    beside finding rows, and the count line computed from the rows and appended when it is missing. A reply that needs
    none of these comes back unchanged."""
    text, shaped = read_shapes(text)
    raw = file_lines(text.rstrip())
    rows = [line for line in raw if FINDING_ROW.match(line) and not HIDDEN_ROW.search(line)]
    dropped = [number for number, line in enumerate(raw) if rows and NONE_LINE.match(line)
               and not LABEL_WORD.search(line) and not HIDDEN_ROW.search(line)]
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
