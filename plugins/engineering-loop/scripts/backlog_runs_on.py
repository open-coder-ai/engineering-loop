"""Check the optional '## Runs on' section of decisions.md: a table of environments, or one 'none: [reason]' line."""
import re

from loop_md import fence_marker, section, table_rows

HEADING = "Runs on"
COLUMNS = ("Environment", "Hosting", "Stored data there", "How it is deployed", "How it is rolled back", "Who deploys")
PERSON = re.compile(r"(?i:person)\s*\(\s*((?i:H)\d+(?:\s*[,;]\s*(?i:H)\d+)*)\s*\)")
CI_ON_MERGE = re.compile(r"(?i:CI on merge)\s*\((.*)\)")
NONE_LINE = re.compile(r"[-*+]?\s*[`*_]*none[`*_]*\s*:[`*_]*\s*(.*)", re.IGNORECASE)
NOBODY = re.compile(r"(?i:none)\s*\((.*)\)")
WHO_FORMS = "'person (H1)', 'CI on merge (workflow name)' or 'none (reason)'"
OPENING = re.compile(r"(?im)^[ \t]*##[ \t]+runs on[ \t]*$")
SEPARATOR_CELL = re.compile(r":?-+:?")
NEVER_AN_ANSWER = ("tbd", "todo", "?", "-")
UNFILLED = "empty, wholly a [bracketed placeholder], or exactly TBD, TODO, ? or -"


def strip_comments(text):
    """Return the text without <!-- --> comments, in one pass; an unclosed one ends the stripping."""
    parts, at = [], 0
    while True:
        start = text.find("<!--", at)
        end = text.find("-->", start + 4) if start >= 0 else -1
        if end < 0:
            parts.append(text[at:])
            return "".join(parts)
        parts.append(text[at:start])
        at = end + 3
        if (start == 0 or text[start - 1] == "\n") and text[at:at + 1] == "\n":
            at += 1  # a comment on lines of its own leaves no blank line between table rows


def runs_on_lines(text):
    """Return the lines under '## Runs on' with comments dropped, or None when decisions.md has no such heading."""
    if not OPENING.search(text):
        return None
    bare = strip_comments(text)
    fence = None
    for line in bare.splitlines():
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
        elif not fence and line.strip().lower() == f"## {HEADING}".lower():
            return section(bare, HEADING)
    return None


def unfilled(cell):
    """Say whether a cell is empty, wholly a [bracketed] placeholder, or exactly TBD, TODO, ? or - (any case)."""
    text = cell.strip()
    return not text or text.lower() in NEVER_AN_ANSWER or re.fullmatch(r"\[[^\[\]]*\]", text) is not None


def none_reasons(lines):
    """Return the reason text of each 'none: reason' line outside the table, in order."""
    found = [NONE_LINE.fullmatch(line.strip()) for line in lines if not line.strip().startswith("|")]
    return [each.group(1).strip(" `*_") for each in found if each]


def columns_of(header):
    """Return {required column name: its index} for the header cells that start with a required name."""
    found = {}
    for index, cell in enumerate(header):
        text = re.sub(r"[`*_]", "", cell).strip().lower()
        for name in COLUMNS:
            if name not in found and (text == name.lower() or text.startswith(name.lower() + " ")):
                found[name] = index
    return found


def who_problem(value, human):
    """Return what is wrong with a Who deploys value, or None when it is a known form naming known human checks."""
    plain = re.sub(r"[`*]", "", value).strip()
    person = PERSON.fullmatch(plain)
    if person:
        named = ["H" + digits for digits in re.findall(r"\d+", person.group(1))]
        unknown = [each for each in dict.fromkeys(named) if each not in human]
        return f"'Who deploys' names {', '.join(unknown)}, which is not in human-checks.md" if unknown else None
    ci = CI_ON_MERGE.fullmatch(plain) or NOBODY.fullmatch(plain)
    if ci and not unfilled(ci.group(1)):
        return None
    return f"'Who deploys' is '{plain}', not {WHO_FORMS}"


def row_findings(number, cells, header_count, index, human):
    """Return the findings for one table row, each naming the row by its Environment (or its number)."""
    env = cells[index["Environment"]] if len(cells) == header_count else ""
    label = f"row {number}" if unfilled(env) else f"row '{env}'"
    prefix = f"decisions.md: '## {HEADING}' {label}: "
    if len(cells) != header_count:
        hint = " (write a pipe inside a cell as \\|)" if len(cells) > header_count else ""
        return [f"{prefix}has {len(cells)} cells but the header has {header_count}{hint}"]
    found = [f"{prefix}'{name}' is {UNFILLED}" for name in COLUMNS if unfilled(cells[index[name]])]
    who = cells[index["Who deploys"]]
    problem = None if unfilled(who) else who_problem(who, human)
    return found + ([prefix + problem] if problem else [])


def tables_of(lines):
    """Return the runs of table lines as lists of lines, a separator row of any dash count made '---' cells."""
    blocks, current = [], None
    for line in lines:
        text = line.strip()
        if not text.startswith("|"):
            current = None
            continue
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if current is not None and len(current) == 1 and all(SEPARATOR_CELL.fullmatch(cell) for cell in cells):
            text = "| " + " | ".join("---" for _ in cells) + " |"
        if current is None:
            current = []
            blocks.append(current)
        current.append(text)
    return blocks


def header_of(block):
    """Return the cells of a table block's first line."""
    rows = table_rows(["| --- |", block[0]])  # a separator line first makes the header read as a body row
    return rows[0] if rows else []  # a block that is only a separator has no header


def table_findings(block, human):
    """Return the findings for the environment table: its required columns, then each row."""
    header = header_of(block)
    index = columns_of(header)
    absent = [name for name in COLUMNS if name not in index]
    if absent:
        return [f"decisions.md: '## {HEADING}' table has no column named {', '.join(repr(n) for n in absent)}; "
                f"the columns are {', '.join(COLUMNS)} (any order, other columns allowed)"]
    found = []
    for number, cells in enumerate(table_rows(block), 1):
        found += row_findings(number, cells, len(header), index, human)
    return found


def none_findings(reason):
    """Return the findings for the reason of a 'none:' line."""
    if not reason:
        return [f"decisions.md: '## {HEADING}' 'none:' line gives no reason; write why the project is never deployed"]
    if unfilled(reason):
        word = "bracketed placeholder" if reason.startswith("[") else "placeholder"
        return [f"decisions.md: '## {HEADING}' 'none:' reason is an unfilled placeholder; "
                f"replace the {word} with the reason"]
    return []


def findings(text, human):
    """Return the findings for decisions.md's '## Runs on' section, none when it has no such section."""
    lines = runs_on_lines(text)
    if lines is None:
        return []
    blocks = tables_of(lines)
    chosen = next((each for each in blocks if len(columns_of(header_of(each))) == len(COLUMNS)),
                  blocks[0] if blocks else None)
    rows, reasons = table_rows(chosen) if chosen else [], none_reasons(lines)
    if rows and reasons:
        return [f"decisions.md: '## {HEADING}' has both a table and a 'none:' line; keep one"]
    if reasons:
        return none_findings(reasons[0])
    if not rows:
        return [f"decisions.md: '## {HEADING}' has neither an environment row nor a 'none: [reason]' line"]
    return table_findings(chosen, human)
