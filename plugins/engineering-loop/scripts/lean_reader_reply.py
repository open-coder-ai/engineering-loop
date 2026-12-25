"""Read the reader's reply: rows in one small form, or NotRead. It takes text and a project folder, nothing else."""
import os
import re

MOST_ROWS = 30
MOST_TEXT = 300  # characters of one field of a row
FORM = re.compile(r"^(?:ROW\s*\||(?:BLOCK|NOTE)\s*\|)", re.IGNORECASE)
LOOK = re.compile(r"^(GONE|STILL)\s*\|\s*#?(\d+)\s*(?:\|\s*(.*))?$", re.IGNORECASE)
TEST = re.compile(r"^(ASKED|UNASKED)\s*\|([^|]*)(?:\|(.*))?$", re.IGNORECASE)
NOTHING = re.compile(r"(?i)nothing found[.!]*")
FORM_ECHOED = re.compile(r"(?i)^(?:ROW\s*\|\s*)?BLOCK or NOTE\s*\|\s*<file>")
UNSEEN = re.compile(r"(?i)\bI\s+(?:could not|couldn[’']t|cannot|can[’']t|was not able to|was unable to|am unable to"
                    r"|did not|didn[’']t)\s+(?:read|open|access|load|view)\b"
                    r"[^.]{0,40}\b(?:diff|change|files?|project)\b")
NO_INPUT = ("", "-", "?", "n/a", "na", "none", "any", "anything", "various", "unknown", "some input", "any input")


class NotRead(Exception):
    """The reply is no report: nobody but the author has read the change."""


def plain(line):
    """Return a line without the bullets, numbering, quoting, bold or table bars a chat puts around it."""
    line = re.sub(r"^(?:[-*+>]\s+|\d+[.)]\s+)+", "", line.strip())
    line = line.strip("*_` ").strip()
    return line[1:].rstrip("|").strip() if line.startswith("|") else line


def lines_of(reply):
    """Return the reply's lines made plain; stop when it is empty or its END line is missing (cut off or refused)."""
    if not isinstance(reply, str) or not reply.strip():
        raise NotRead("it gave no reply")
    lines = [plain(line) for line in reply.splitlines()]
    if not any(re.fullmatch(r"(?i)end[.]?", line) for line in lines):
        raise NotRead("its reply has no END line: cut off, refused or not in the form asked for")
    return lines


def clean(text):
    """Return one field as short plain text that cannot pass for a marker line of the program's."""
    text = "".join(one if one.isprintable() else " " for one in str(text)).strip().strip("`").strip()
    text = text.replace("<!--", "< !--").replace("-->", "-- >")
    return text if len(text) <= MOST_TEXT else text[:MOST_TEXT - 3] + "..."


def cells(line):
    """Return (level, file, line, input, says) of a row line, a missing cell empty."""
    parts = [part.strip() for part in line.split("|")]
    if parts[0].upper() == "ROW":
        parts = parts[1:]
    level = parts[0].strip("*_` []").upper() if parts else ""
    rest = parts[1:]
    named = re.fullmatch(r"(.+?):L?(\d+)(?:-\d+)?", rest[0].strip("`* ")) if rest else None
    if named and not (len(rest) > 1 and re.fullmatch(r"L?\d+(?:-\d+)?", rest[1])):
        rest = [named.group(1), named.group(2), *rest[1:]]
    rest += [""] * (4 - len(rest))
    number = re.match(r"(?i)(?:line\s*|L)?(\d{1,9})\b", rest[1])
    says = " | ".join(filter(None, rest[3:]))
    return level, rest[0].strip("`* "), int(number.group(1)) if number else 0, rest[2], says


def in_project(repo, name, line):
    """Return (the path as the project names it, '') or (the name as given, why it is no line of the project)."""
    top = os.path.realpath(repo)
    spelled = name.replace("\\", "/")
    try:
        full = os.path.realpath(os.path.join(top, spelled))
        inside = os.path.commonpath([top, full]) == top
        if not inside or not os.path.isfile(full):
            return name, "no such file in the project"
        with open(full, "rb") as handle:
            count = sum(1 for _ in handle)
    except (OSError, ValueError):
        return name, "no such file in the project"
    short = os.path.relpath(full, top).replace(os.sep, "/")
    return short, "" if 1 <= line <= count else "no such line in the file"


def row(level, name, line, given, says, repo):
    """Return one row as section 5 has it; one without a real file, line and concrete input is a NOTE."""
    why = []
    if name:
        name, missing = in_project(repo, name, line)
        why += [missing] if missing else []
    else:
        why.append("no file named")
    if given.strip("`\"' .").lower() in NO_INPUT:
        why.append("no concrete input")
    if not says:
        why.append("does not say what happens")
    level = "BLOCK" if level == "BLOCK" and not why else "NOTE"
    remark = f" ({'; '.join(why)})" if why else ""
    return {"level": level, "file": clean(name), "line": line, "says": clean(says) + remark, "input": clean(given)}


def capped(found):
    """Return the rows, the blocking ones first, with one NOTE for what is over the most shown."""
    found.sort(key=lambda one: one["level"] != "BLOCK")
    most = max(MOST_ROWS, sum(one["level"] == "BLOCK" for one in found))  # no blocking row is ever left out
    if len(found) > most:
        more = len(found) - most
        found[most:] = [note(f"{more} more rows of the reader are not shown")]
    return found


def note(says):
    """Return a NOTE row of the program's own."""
    return {"level": "NOTE", "file": "", "line": 0, "says": says, "input": ""}


def unmarked(line):
    """Return the line with the mark-up a chat puts around its first two cells taken off."""
    parts = line.split("|")
    return " | ".join([*(part.strip(" *_`") for part in parts[:2]), *parts[2:]]) if len(parts) > 1 else line


def meant_to_block(line):
    """Say whether a line that is not in the form is a blocking row all the same (BLOCK in capitals, then cells or
    a colon); a sentence about blocking rows, or "BLOCK: none", is not."""
    found = re.match(r"(?:ROW\b[\W_]*)?BLOCK(?:ING|ED)?\b[\s*_`\]]*(.*)$", re.sub(r"^[\W_]+", "", line))
    if not found:
        return False
    rest = found.group(1)
    return "|" in line or rest[:1] in (":", "-", "–", "—") and not re.match(r"(?i)\W*(none|nothing|no\b|0\b)", rest)


def kept_open(line):
    """Return the open row of a blocking line that cannot be read, shown as it came."""
    return {"level": "BLOCK", "file": "", "line": 0, "input": "",
            "says": clean(f"a blocking row that could not be read: {line}")}


def rows_in(lines, repo):
    """Return the rows of a reply's lines; the form's own example line is not one, and no blocking row is dropped."""
    found = []
    for line in lines:
        bare = unmarked(line)
        if FORM.match(bare):
            level, name, *rest = cells(bare)
            if (level, name) == ("BLOCK OR NOTE", "<file>"):
                continue
            odd = level != "BLOCK" and level.startswith("BLOCK")
            found.append(kept_open(line) if odd else row(level, name, *rest, repo))
        elif meant_to_block(line):
            found.append(kept_open(line))
    return found


def line_of(repo, test):
    """Return the line of the project where a test's name first stands, or 0 (removed, or no such file)."""
    file, _, name = test.partition("::")
    name = re.split(r"[\[(]", name.split("::")[-1])[0]
    try:
        with open(os.path.join(repo, file), encoding="utf-8", errors="replace") as handle:
            return next((at for at, line in enumerate(handle, 1) if name and name in line), 0)
    except (OSError, ValueError):
        return 0


def answers(lines, tests, repo):
    """Return the BLOCK rows of the changed tests the request is said not to ask for; each test needs an answer."""
    said = {}
    for line in lines:
        answer = TEST.match(line)
        if answer and answer.group(2).strip() != "<test>":
            name = answer.group(2).strip().strip("`")
            if said.get(name, ("", ""))[0] != "UNASKED":
                said[name] = (answer.group(1).upper(), clean(answer.group(3) or ""))
    found = []
    for one in tests:
        word, why = said.get(one["test"], ("", ""))
        if not word:
            raise NotRead(f"it did not say whether the request asks for the change of {one['test']}")
        if word == "UNASKED":
            says = f"{one['point'] or 'the request'} does not ask for this changed expectation"
            says += f": {why}" if why else ""
            file, line = clean(one["test"].split("::")[0]), line_of(repo, one["test"])
            said_of = {"says": clean(says), "input": clean(one["test"])}
            found.append({"level": "BLOCK", "file": file, "line": line, **said_of})
    return found


def no_reading(lines):
    """Return why a reply with no row is no reading for all its NOTHING FOUND, or ''."""
    if any(FORM_ECHOED.match(unmarked(line)) for line in lines):
        return "it sent the form back instead of a reply"
    if any(UNSEEN.search(line) for line in lines):
        return "it says it could not read the change"
    return ""


def report(reply, repo, tests=None):
    """Return the rows of a first report; [] only for a reply that says nothing was found and has no row."""
    lines = lines_of(reply)
    found = answers(lines, tests or [], repo) + rows_in(lines, repo)
    if not found and not tests and not any(NOTHING.fullmatch(line) for line in lines):
        raise NotRead("its reply has no row and does not say NOTHING FOUND")
    if not found and (why := no_reading(lines)):
        raise NotRead(why)
    return capped(found)


def look(reply, repo, asked):
    """Return the asked BLOCK rows the second look did not call gone, plus any other row as a NOTE."""
    lines = lines_of(reply)
    said = {}
    for line in lines:
        answer = LOOK.match(line)
        if answer:
            number, word = int(answer.group(2)), answer.group(1).upper()
            if said.get(number, ("", ""))[0] != "STILL":  # one STILL stands, whatever else is said
                said[number] = (word, clean(answer.group(3) or ""))
    if not said:
        raise NotRead("its reply answers none of the rows it was asked about")
    open_rows = []
    for number, held in enumerate(asked, 1):
        word, now = said.get(number, ("", ""))
        if word == "GONE":
            continue
        remark = f"; at the second look: {now}" if now else "" if word else " (not answered at the second look)"
        open_rows.append({**held, "says": held["says"] + remark})
    others = [{**one, "level": "NOTE", "says": one["says"] + " (not asked at the second look)"}
              for one in rows_in(lines, repo)]
    return capped(open_rows + others)
