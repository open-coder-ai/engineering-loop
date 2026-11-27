"""Read a BMAD PRD and its architecture file into a Draft."""
import glob
import os
import re

from import_spec_common import (
    BULLET, TO_FILL, Draft, bullets, clean, find, first_sentence, paragraph, sections, source_text, table_cells)
from loop_md import stop


OKR = re.compile(r"\bOKR-(\d+)\b")
INVARIANT = re.compile(r"\bINV-(\d+)\b")
DECISION = re.compile(r"\bAD-(\d+)\b")
EPIC = re.compile(r"^[*_\s]*(E\d+|Epic\s*\d+)\b[*_\s]*[:.\u2013\u2014-]*\s*(.*)$", re.IGNORECASE)
ASSUMPTION = re.compile(r"\[ASSUMPTION[^\]]*\]")
FUNCTIONAL = re.compile(r"\b((?:E\d+-)?FR-?\d+)\b[*_\s]*[:.\u2013\u2014-]\s*(.+)$")


def bmad_files(source, architecture):
    """Return (the PRD file, the architecture file or None) for a source file or folder."""
    if os.path.isfile(source):
        return source, architecture
    found = sorted(path for path in glob.glob(os.path.join(source, "**", "*.md"), recursive=True)
                   if os.path.basename(path).lower().startswith("prd"))
    if not found:
        stop(f"{os.path.basename(source)} holds no PRD file (a .md file whose name starts with prd)")
    guess = sorted(path for path in glob.glob(os.path.join(source, "**", "*.md"), recursive=True)
                   if re.search(r"arch|spine", os.path.basename(path), re.IGNORECASE))
    return found[0], architecture or (guess[0] if guess else None)


def mentioned(lines, pattern):
    """Return [(id number, text after it)] for each line that names an ID of the pattern, first sighting only."""
    found = {}
    for line in lines:
        cells = table_cells(line)
        text = " | ".join(cells) if cells else line
        match = pattern.search(text)
        if match and match.group(1) not in found:
            rest = clean(text[match.end():]).strip(" :.-|\u2013\u2014")
            found[match.group(1)] = rest or clean(text)
    return list(found.items())


def bmad_epics(lines):
    """Return [(title, description)] for each epic of the epic map, read from table rows, bullets or headings."""
    entries = []
    for line in lines:
        cells = table_cells(line)
        if cells and len(cells) > 1 and re.fullmatch(r"(?:E\d+|Epic\s*\d+)", cells[0], re.IGNORECASE):
            entries.append([cells[1], " ".join(cells[2:])])
            continue
        text = re.sub(r"^\s*(?:[-*]|#{1,6})\s+", "", line)
        match = EPIC.match(text) if not line.startswith((" ", "\t")) else None
        if match:
            parts = re.split(r"\s+[\u2013\u2014-]\s+|:\s+", clean(match.group(2)), maxsplit=1)
            entries.append([parts[0] or match.group(1), parts[1] if len(parts) > 1 else ""])
        elif entries and BULLET.match(line) and line.startswith((" ", "\t")):
            entries[-1][1] = (entries[-1][1] + " " + clean(BULLET.match(line).group(2))).strip()
    return [tuple(entry) for entry in entries]


def import_bmad(source, architecture):
    """Read a BMAD PRD (and its architecture file, when there is one) into a Draft."""
    prd_path, arch_path = bmad_files(source, architecture)
    prd = source_text(prd_path)
    title = re.search(r"^#\s+(.+)$", prd, re.MULTILINE)
    name = clean(title.group(1)) if title else ""
    name = re.sub(r"^(?:PRD|Product Requirements Document)\s*[:\u2013\u2014-]\s*", "", name)
    draft = Draft(name or os.path.splitext(os.path.basename(prd_path))[0], f"BMAD PRD {os.path.basename(prd_path)}")
    parts = sections(prd, 2)
    problem = find(parts, r"^(Problem|Goals and Background|Background|Summary|Overview)")
    draft.goal = paragraph(problem)
    if not draft.goal:
        draft.ask("prd: no problem statement was found; write the brief's Goal")
    users = [cells for line in problem + find(parts, r"^Users") for cells in [table_cells(line)] if cells]
    draft.users = [(cells[0], cells[1]) for cells in users[1:] if len(cells) > 1]
    if not draft.users:
        draft.ask("brief.md: Users is empty; the PRD names no user table")
    okrs = mentioned(find(parts, r"OKR"), OKR)
    functional = [(m.group(1), clean(m.group(2))) for m in map(FUNCTIONAL.search, prd.splitlines()) if m]
    draft.goals = [f"OKR-{number}: {text}" for number, text in okrs] or [f"{key}: {text}" for key, text in functional]
    ids = {f"OKR-{number}": index for index, (number, _) in enumerate(okrs)}
    scope = find(parts, r"^Scope")
    flag = False
    for line in scope:
        if re.search(r"non-goals?|out of scope|not doing", line, re.IGNORECASE) and not BULLET.match(line):
            flag = True
        elif re.match(r"^\s*#{3,}\s", line) or (line.strip().endswith(":") and not BULLET.match(line)):
            flag = bool(re.search(r"non-goal|out of scope|not doing", line, re.IGNORECASE))
        elif flag and BULLET.match(line):
            draft.not_doing.append(clean(BULLET.match(line).group(2)))
    draft.rules = [f"INV-{number}: {text}" for number, text in mentioned(find(parts, r"^Invariants"), INVARIANT)]
    for line in prd.splitlines():
        if "[ASSUMPTION" in line:
            draft.ask("prd: assumption to confirm: " + clean(ASSUMPTION.sub("", line)).strip("-*# "))
        if re.search(r"\bOQ-\d+\b", line):
            draft.ask(f"prd: open question: {clean(line).strip('-*# ')}")
    for text in bullets(find(parts, r"^Deferred")):
        draft.ask(f"prd: deferred: {text}")
    for epic, text in bmad_epics(find(parts, r"^Epic (map|list)")):
        draft.item(epic, f"{epic}: {first_sentence(text) or epic}", [first_sentence(text) or epic], 1,
                   [ids[f"OKR-{found}"] for found in OKR.findall(epic + " " + text) if f"OKR-{found}" in ids])
    if not draft.items:
        draft.ask("prd: no epic map was found; write the backlog items")
    else:
        draft.ask("backlog.md: each item's size is its number of Must lines, not an estimate; set it")
    if arch_path:
        arch = source_text(arch_path)
        headed = {match.group(1) for title_, _ in sections(arch, 3) for match in [DECISION.search(title_)] if match}
        for title_, body in sections(arch, 3):
            found = DECISION.search(title_)
            if found:
                name_ = clean(title_[found.end():]).strip(" :.-\u2013\u2014") or clean(title_)
                draft.decisions.append((name_, first_sentence(paragraph(body)) or TO_FILL))
        for number, text in mentioned(arch.splitlines(), DECISION):
            if number not in headed:
                draft.decisions.append((text, TO_FILL))
        draft.source += f" and architecture file {os.path.basename(arch_path)}"
    else:
        draft.ask("decisions.md: no architecture file was given (--architecture FILE); record the architectural "
                  "choices")
    return draft
