"""The lines of a findings file, and the other shapes a reviewer's reply may arrive in, rewritten to them."""
import re
import unicodedata

LINE_END = re.compile(r"\r\n|\r|\n")
# a character str.splitlines breaks at but a findings file does not, then a row label: a row hidden inside another
HIDDEN_ROW = re.compile(r"[\v\f\x1c-\x1e\x85\u2028\u2029]\s*(?:[-*]\s+)?\**(?:non-)?blocking\**\s*:", re.IGNORECASE)
COUNT_LINE = re.compile(r"^findings: (\d+) blocking, (\d+) non-blocking\.?$")
FINDING_ROW = re.compile(r"^(?:[-*]\s+)?\**(blocking|non-blocking)\**\s*:\**\s*\S", re.IGNORECASE)
NONE_LINE = re.compile(r"^none:\s*\S", re.IGNORECASE)
COUNTED_LINE = re.compile(r"^counted:\s*\S", re.IGNORECASE)
WITHDRAWN_ROW = re.compile(r"^(?:[-*]\s+)?withdrawn:\s*(blocking:\s*\S.*)$", re.IGNORECASE)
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
