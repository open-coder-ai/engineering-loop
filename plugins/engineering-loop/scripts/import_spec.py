"""Import a Spec Kit, OpenSpec or BMAD spec as a draft project folder for intake; a person reviews and approves it."""
import argparse
import datetime
import glob
import os
import re
import sys

import check_backlog
from loop_md import console_replace, fence_marker, read_text, stop, write_atomic

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "import_spec_templates")
FORMATS = ("speckit", "openspec", "bmad")
TO_FILL = "to fill in"
LIMIT = check_backlog.DEFAULT_LIMIT
MAX_BYTES = 2_000_000
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029]")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
CHECKBOX = re.compile(r"^\s*-\s*\[[ xX]\]\s*(.*)$")
BULLET = re.compile(r"^(\s*)[-*]\s+(.*\S)\s*$")


class Draft:
    """What an import found, in the tool-neutral shape the six files are written from."""

    def __init__(self, name, source):
        """Start an empty draft named for the project and the source it came from."""
        self.name, self.source, self.goal = name, source, ""
        self.users, self.goals, self.not_doing, self.reference, self.questions = [], [], [], [], []
        self.decisions, self.stack, self.deps, self.rules, self.items = [], [], [], [], []

    def ask(self, text):
        """Record one open question, once."""
        if text not in self.questions:
            self.questions.append(text)

    def item(self, title, goal, must, size, goals=()):
        """Add a backlog item; goals are indexes into self.goals."""
        self.items.append({"title": title, "goal": goal, "must": list(must), "size": size, "goals": list(goals)})


def clean(text):
    """Return text on one line with control characters, markdown emphasis and the loop's field separator removed."""
    text = CONTROL.sub(" ", str(text)).replace("**", "").replace("__", "").replace("<!--", "< !--")
    return " ".join(text.replace(" \u00b7 ", " - ").split())


def cell(text):
    """Return text safe inside one table cell."""
    return clean(text).replace("|", "\\|") or TO_FILL


def slug(name):
    """Return the name as lowercase letters and digits with single hyphens, as a project branch needs."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "imported"


def source_text(path):
    """Return a source file's text; stop on a symbolic link, a file over 2 MB, or one that cannot be read."""
    if os.path.islink(path):
        stop(f"{os.path.basename(path)} is a symbolic link; import the real file")
    if os.path.getsize(path) > MAX_BYTES:
        stop(f"{os.path.basename(path)} is over {MAX_BYTES} bytes; it is not a spec this importer reads")
    return read_text(path)


def sections(text, level):
    """Return [(title, lines)] for each heading of exactly this level; lines run to the next heading of this level."""
    found, current, fence = [], None, None
    for line in text.splitlines():
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
        head = None if fence or marker else HEADING.match(line)
        if head and len(head.group(1)) <= level:
            current = [head.group(2), []] if len(head.group(1)) == level else None
            if current:
                found.append(current)
        elif current is not None:
            current[1].append(line)
    return [(title, lines) for title, lines in found]


def find(found, pattern):
    """Return the lines of the first section whose title matches the pattern, or an empty list."""
    return next((lines for title, lines in found if re.search(pattern, title, re.IGNORECASE)), [])


def paragraph(lines):
    """Return the first run of plain text lines as one string."""
    run = []
    for line in lines:
        plain = line.strip() and not re.match(r"^\s*(#|\||[-*]\s|\d+[.)]\s|```|<!--)", line)
        if plain:
            run.append(line.strip())
        elif run:
            break
    return clean(" ".join(run))


def bullets(lines, top=True):
    """Return the text of each bullet line (only the unindented ones when top), a checkbox line left out."""
    found = []
    for line in lines:
        item = BULLET.match(line)
        if item and not CHECKBOX.match(line) and (not top or not item.group(1)):
            found.append(clean(item.group(2)))
    return found


def first_sentence(text):
    """Return the text up to its first full stop followed by a space, at most 240 characters."""
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0][:240]


def table_cells(line):
    """Return the cells of a table row, or None for a separator or a line that is no row."""
    if not line.strip().startswith("|"):
        return None
    cells = [clean(part) for part in line.strip().strip("|").split("|")]
    return None if all(re.fullmatch(r":?-{3,}:?", part) for part in cells) else cells


def significant(text):
    """Return the lowercase words of four letters or more in a text."""
    return {word for word in re.findall(r"[a-z]{4,}", text.lower())}


def trace(draft):
    """Give every item a goal and every goal an item, asking about each guess."""
    if not draft.goals:
        draft.ask("brief.md: no goal was found in the source; write the goals (G1, G2, ...) and name them in each item")
        return
    for number, item in enumerate(draft.items, 1):
        if not item["goals"]:
            item["goals"] = [0]
            draft.ask(f"W{number:03d} names G1 only because nothing in the source ties it to a goal; confirm or change")
    covered = {index for item in draft.items for index in item["goals"]}
    for index in range(len(draft.goals)):
        if index not in covered and draft.items:
            draft.items[-1]["goals"].append(index)
            draft.ask(f"G{index + 1} is traced to no item in the source; it is on the last item only so the check "
                      "passes: move it to the item that proves it")


# Spec Kit: <feature>/spec.md, plan.md, tasks.md

STORY = re.compile(r"User Story\s+(\d+)\s*[-:\u2013\u2014]?\s*(.*?)\s*(?:\(\s*Priority:\s*(P\d+)\s*\))?\s*$",
                   re.IGNORECASE)
TASK = re.compile(r"^\s*-\s*\[[ xX]\]\s+(T\d+)\s*((?:\[[^\]]+\]\s*)*)(.*)$")
CLARIFY = re.compile(r"\[NEEDS CLARIFICATION:?\s*([^\]]*)\]")
TECH_FIELD = re.compile(r"^\*\*([^*]+)\*\*:\s*(.*)$")
UNSET = re.compile(r"^(?:N/?A|none|NEEDS CLARIFICATION|\[.*\])", re.IGNORECASE)


def speckit_stories(spec, draft):
    """Return {story number: (title, priority, goal text, must lines)} from spec.md's user stories, in file order."""
    stories = {}
    for title, lines in sections(spec, 3):
        found = STORY.search(title)
        if not found:
            continue
        number, priority = int(found.group(1)), found.group(3)
        name = clean(found.group(2)) or f"User story {number}"
        scenarios = [clean(re.sub(r"^\s*\d+[.)]\s*", "", line)) for line in lines
                     if re.match(r"^\s*\d+[.)]\s+\*{0,2}Given", line)]
        independent = next((clean(line.split(":", 1)[1].lstrip("* ")) for line in lines
                            if line.strip().startswith("**Independent Test")), "")
        must = ([f"Independent test: {independent}"] if independent else []) + scenarios
        if not scenarios:
            draft.ask(f"spec.md: user story {number} has no acceptance scenario; write what a test can prove")
        stories[number] = (name, priority or "", paragraph(lines), must)
    return stories


def speckit_phases(tasks):
    """Return [(phase title, [(task id, story numbers, text)])] from tasks.md."""
    phases = []
    for title, lines in sections(tasks, 2):
        found = []
        for line in lines:
            task = TASK.match(line)
            if task:
                stories = [int(number) for number in re.findall(r"\[US(\d+)\]", task.group(2))]
                found.append((task.group(1), stories, clean(task.group(3))))
        if found:
            phases.append((re.sub(r"^Phase\s+\d+\s*[:.-]?\s*", "", clean(title)), found))
    return phases


def speckit_technical(plan, draft):
    """Read plan.md's Technical Context into decisions, stack rows and dependencies; ask about each unset field."""
    for title, lines in sections(plan, 2):
        if not re.search(r"Technical Context", title, re.IGNORECASE):
            continue
        for line in lines:
            field = TECH_FIELD.match(line.strip())
            if not field:
                continue
            part, value = clean(field.group(1)), clean(field.group(2))
            if UNSET.match(value) or not value:
                draft.ask(f"plan.md: {part} is not set; decide it and record it in decisions.md")
                continue
            draft.decisions.append((f"{part}: {value}", "imported from plan.md Technical Context"))
            draft.stack.append((part, value))
            if part.lower().startswith("primary dependencies"):
                draft.deps += [clean(name) for name in value.split(",") if clean(name)]


def speckit_items(draft, stories, phases):
    """Add one item per task phase (a story's phase carries the story's scenarios), else one per story."""
    order = list(stories)
    used = set()
    for title, found in phases:
        tagged = sorted({number for _, numbers, _ in found for number in numbers if number in stories})
        if len(tagged) == 1:
            name, priority, goal, must = stories[tagged[0]]
            used.add(tagged[0])
            draft.item(name, goal or name, must or [text for _, _, text in found], len(found), [order.index(tagged[0])])
        else:
            used.update(tagged)
            draft.item(title or "Setup", f"{title}: the tasks of this phase are done.", [text for _, _, text in found],
                       len(found), [order.index(number) for number in tagged])
    for number in order:
        if number not in used:
            name, priority, goal, must = stories[number]
            draft.item(name, goal or name, must, max(1, len(must)), [order.index(number)])
            draft.ask(f"W{len(draft.items):03d} comes from a user story that tasks.md does not cover; its size is the "
                      "number of Must lines, not an estimate")


def import_speckit(folder):
    """Read a Spec Kit feature folder (spec.md, optionally plan.md and tasks.md) into a Draft."""
    spec = source_text(os.path.join(folder, "spec.md"))
    title = re.search(r"^#\s+(?:Feature Specification:\s*)?(.+)$", spec, re.MULTILINE)
    draft = Draft(clean(title.group(1)) if title else os.path.basename(folder),
                  f"Spec Kit feature folder {os.path.basename(folder)}")
    given = re.search(r"\*\*Input\*\*:\s*(.+)$", spec, re.MULTILINE)
    stories = speckit_stories(spec, draft)
    draft.goal = clean(re.sub(r"^User description:\s*", "", given.group(1)).strip('" ')) if given else ""
    if not draft.goal or draft.goal == "$ARGUMENTS":
        draft.goal = next(iter(stories.values()))[2] if stories else ""
        draft.ask("brief.md: Goal is the first user story's text; write three or four sentences on what exists "
                  "when done")
    draft.goals = [f"{name}: {goal}".strip(": ") + (f" ({priority})" if priority else "")
                   for name, priority, goal, _ in stories.values()]
    for line in bullets(find(sections(spec, 2), r"^Assumptions")):
        if re.search(r"out of scope|not (?:in scope|supported)", line, re.IGNORECASE):
            draft.not_doing.append(line)
    for text in CLARIFY.findall(spec):
        draft.ask(f"spec.md: {clean(text)}")
    for title_, lines in sections(spec, 2):
        if re.search(r"^Requirements|^Success Criteria", title_, re.IGNORECASE):
            draft.reference += [clean(line.strip()[2:]) for line in lines if re.match(r"^\s*-\s+\*\*(?:FR|SC)-", line)]
    draft.reference += [f"Edge case: {text}" for text in bullets(find(sections(spec, 3), r"^Edge Cases"))]
    plan_path = os.path.join(folder, "plan.md")
    if os.path.isfile(plan_path):
        plan = source_text(plan_path)
        speckit_technical(plan, draft)
        draft.questions += [f"plan.md: {clean(text)}" for text in CLARIFY.findall(plan)
                            if f"plan.md: {clean(text)}" not in draft.questions]
    else:
        draft.ask("plan.md is missing: record the stack in decisions.md")
    tasks_path = os.path.join(folder, "tasks.md")
    phases = speckit_phases(source_text(tasks_path)) if os.path.isfile(tasks_path) else []
    if not phases:
        draft.ask("tasks.md is missing or lists no task: each item's size is its number of Must lines, not an estimate")
    speckit_items(draft, stories, phases)
    return draft


# OpenSpec: <change>/proposal.md, design.md, tasks.md, specs/<domain>/spec.md

DELTA = re.compile(r"^(ADDED|MODIFIED|REMOVED)\s+Requirements", re.IGNORECASE)


def openspec_requirements(folder, draft):
    """Return [(domain, name, text, scenario lines)] for each added or modified requirement of the delta specs."""
    found = []
    for path in sorted(glob.glob(os.path.join(folder, "specs", "**", "spec.md"), recursive=True)):
        domain = os.path.basename(os.path.dirname(path))
        text = source_text(path)
        for kind, lines in sections(text, 2):
            delta = DELTA.match(kind.strip())
            if not (delta or kind.strip().lower() == "requirements"):
                continue
            for name, body in sections("\n".join(lines), 3):
                name = re.sub(r"^Requirement:\s*", "", clean(name))
                if delta and delta.group(1).upper() == "REMOVED":
                    draft.ask(f"specs/{domain}: requirement '{name}' is removed; no item is written for a removal, "
                              "add one")
                    continue
                scenarios = []
                for scenario, lines_ in sections("\n".join(body), 4):
                    steps = [clean(line) for line in bullets(lines_, top=False)]
                    scenarios.append(f"{clean(re.sub(r'^Scenario:\s*', '', scenario))}: " + ", ".join(steps))
                found.append((domain, name, paragraph(body), scenarios))
    return found


def numberless(text):
    """Return a task's text without its leading number (1.2)."""
    return clean(re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", text))


def openspec_groups(tasks):
    """Return [(group title, [task text])] from tasks.md; tasks outside any group go in one group with no title."""
    groups = []
    for title, lines in sections(tasks, 2):
        texts = [numberless(match.group(1)) for match in map(CHECKBOX.match, lines) if match]
        if texts:
            groups.append((re.sub(r"^\d+\.?\s*", "", clean(title)), texts))
    loose = [numberless(match.group(1)) for match in map(CHECKBOX.match, tasks.splitlines()) if match]
    return groups or ([("", loose)] if loose else [])


def import_openspec(folder):
    """Read an OpenSpec change folder (proposal.md, design.md, tasks.md, specs/) into a Draft."""
    proposal = source_text(os.path.join(folder, "proposal.md"))
    title = re.search(r"^#\s+(?:Proposal:\s*)?(.+)$", proposal, re.MULTILINE)
    draft = Draft(clean(title.group(1)) if title else os.path.basename(folder),
                  f"OpenSpec change folder {os.path.basename(folder)}")
    parts = sections(proposal, 2)
    draft.goal = paragraph(find(parts, r"^(Intent|Why)"))
    if not draft.goal:
        draft.ask("proposal.md has no Intent or Why paragraph: write the brief's Goal")
    scope = find(parts, r"^Scope")
    out_of_scope = False
    for line in scope:
        if re.match(r"^\s*out of scope", line, re.IGNORECASE):
            out_of_scope = True
        elif re.match(r"^\s*in scope", line, re.IGNORECASE):
            out_of_scope = False
        item = BULLET.match(line)
        if item and out_of_scope:
            draft.not_doing.append(clean(item.group(2)))
    draft.not_doing += [text for text in bullets(find(parts, r"^Out of scope")) if text not in draft.not_doing]
    draft.reference += [f"What changes: {text}" for text in bullets(find(parts, r"^What Changes"))]
    draft.reference += [f"Approach: {paragraph(find(parts, '^Approach'))}"] if find(parts, "^Approach") else []
    design_path = os.path.join(folder, "design.md")
    if os.path.isfile(design_path):
        for name, body in sections(source_text(design_path), 3):
            if name.lower().startswith("decision:"):
                draft.decisions.append((clean(name[len("decision:"):]), first_sentence(paragraph(body)) or TO_FILL))
    else:
        draft.ask("design.md is missing: record the technical choices in decisions.md")
    requirements = openspec_requirements(folder, draft)
    draft.goals = [f"{domain}: {name}" + (f" - {first_sentence(text)}" if text else "")
                   for domain, name, text, _ in requirements]
    tasks_path = os.path.join(folder, "tasks.md")
    groups = openspec_groups(source_text(tasks_path)) if os.path.isfile(tasks_path) else []
    if groups:
        for title_, texts in groups:
            words = significant(title_ + " " + " ".join(texts))
            goals = [number for number, (_, name, _, _) in enumerate(requirements) if significant(name) & words]
            label = title_ or draft.name
            draft.item(label, f"{label}: every task of this group is done.", texts[:LIMIT], len(texts), goals)
            if len(texts) > LIMIT:
                draft.ask(f"W{len(draft.items):03d} has {len(texts)} tasks, over the limit of {LIMIT}: split it")
    else:
        draft.ask("tasks.md is missing or lists no task: one item per requirement, sized by its number of Must lines")
        for number, (domain, name, text, scenarios) in enumerate(requirements):
            draft.item(name, text or name, scenarios[:LIMIT] or [name], max(1, len(scenarios)), [number])
    return draft


# BMAD: prd-<slug>/prd-<slug>.md, and an architecture file with decisions AD-1, AD-2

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


# Writing the folder

def template(name, **tokens):
    """Return a template file with each __TOKEN__ swapped for its value."""
    text = read_text(os.path.join(TEMPLATES, name))
    for key, value in tokens.items():
        text = text.replace(f"__{key}__", value)
    return text


def table(rows):
    """Return table body rows, one line each, from tuples of cells."""
    return "\n".join("| " + " | ".join(cell(part) for part in row) + " |" for row in rows)


def lines(values):
    """Return values as markdown bullet lines."""
    return "\n".join(f"- {clean(value)}" for value in values)


def render_items(draft):
    """Return backlog.md's items, each after the one before it and naming every rule and decision."""
    rules = ", ".join(f"P{number}" for number in range(1, len(draft.rules) + 1)) or "none"
    decisions = ", ".join(f"D{number}" for number in range(1, len(draft.decisions) + 1)) or "none"
    found = []
    for number, item in enumerate(draft.items, 1):
        goals = ", ".join(f"G{index + 1}" for index in sorted(set(item["goals"]))) or "none"
        found.append(template(
            "item.md", ID=f"W{number:03d}", TITLE=clean(item["title"]) or f"W{number:03d}",
            GOAL=clean(item["goal"]) or TO_FILL, AFTER=f"W{number - 1:03d}" if number > 1 else "none",
            SIZE=str(max(1, item["size"])), MUST="\n".join(f"  - {clean(line)}" for line in item["must"] or [TO_FILL]),
            NOT_DOING="the scope of the other items", GOALS=goals, RULES=rules, DECISIONS=decisions))
    return "".join(found).rstrip("\n") + "\n"


def closing_questions(draft):
    """Ask what every import leaves for the person, after the importer's own questions."""
    if draft.rules:
        draft.ask("rules.md: each imported rule names no enforcement yet; give each one (test, guardrail, sensitive "
                  "path, check pack or gate)")
    else:
        draft.ask("rules.md: no standing rule was imported; add the rules every item must honour, or leave it empty")
    draft.ask("preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers; fill them in")
    if draft.reference:
        draft.ask("brief.md: the requirements under 'Imported requirements and criteria' are traced to no item; put "
                  "each in the Must line of the item that proves it")


def render(draft):
    """Return {file name: text} of the six files a project folder holds, written from the templates."""
    name, branch = clean(draft.name), f"project/{slug(draft.name)}"
    reference = template("reference.md", LINES=lines(draft.reference)) if draft.reference else "\n"
    brief = template(
        "brief.md", NAME=name, SOURCE=clean(draft.source), DATE=datetime.date.today().isoformat(), BRANCH=branch,
        GOAL=draft.goal or TO_FILL, USERS=table(draft.users or [(TO_FILL, TO_FILL)]),
        GOALS=table([(f"G{number}", goal, "M1") for number, goal in enumerate(draft.goals, 1)]),
        NOT_DOING=lines(draft.not_doing or [TO_FILL]), MILESTONE=name, REFERENCE=reference,
        QUESTIONS=lines(draft.questions))
    rules = table([(f"P{number}", rule, TO_FILL, TO_FILL, TO_FILL) for number, rule in enumerate(draft.rules, 1)])
    decisions = table([(f"D{number}", text, TO_FILL, why, "imported")
                       for number, (text, why) in enumerate(draft.decisions, 1)])
    return {
        "brief.md": brief,
        "rules.md": template("rules.md", NAME=name, RULES=rules),
        "decisions.md": template(
            "decisions.md", NAME=name, DECISIONS=decisions,
            STACK=table([(part, choice, TO_FILL) for part, choice in draft.stack]),
            DEPENDENCIES=", ".join(draft.deps) if draft.deps else "none   <!-- to fill in -->"),
        "backlog.md": template("backlog.md", NAME=name, MILESTONE=name, ITEMS=render_items(draft)),
        "preflight.md": template("preflight.md", NAME=name, BRANCH=branch),
        "human-checks.md": template("human-checks.md", NAME=name),
    }


def detect(source):
    """Return the format a source looks like: a Spec Kit folder, an OpenSpec change folder, else BMAD."""
    if os.path.isdir(source):
        if os.path.isfile(os.path.join(source, "spec.md")):
            return "speckit"
        if os.path.isfile(os.path.join(source, "proposal.md")):
            return "openspec"
    return "bmad"


def refuse_unsafe(out):
    """Stop when the folder already holds an approval or one of the six files: an approved folder is never rewritten."""
    for where in (out, os.path.join(out, "project")):
        if os.path.exists(os.path.join(where, check_backlog.APPROVAL)):
            stop(f"{out} already holds {check_backlog.APPROVAL}: an approved project folder is never written over")
    held = [name for name in check_backlog.FILES if os.path.exists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


def run(source, out, kind, architecture):
    """Import the source into the folder; return the exit code."""
    if not os.path.exists(source):
        stop(f"{source} does not exist")
    kind = kind or detect(source)
    needed = {"speckit": "spec.md", "openspec": "proposal.md"}.get(kind)
    if needed and not os.path.isfile(os.path.join(source, needed)):
        stop(f"{source} is not a {kind} folder: {needed} is missing")
    refuse_unsafe(out)
    draft = {"speckit": lambda: import_speckit(source), "openspec": lambda: import_openspec(source),
             "bmad": lambda: import_bmad(source, architecture)}[kind]()
    trace(draft)
    closing_questions(draft)
    files = render(draft)
    os.makedirs(out, exist_ok=True)
    for name in check_backlog.FILES:
        write_atomic(os.path.join(out, name), files[name])
    print(f"import_spec: {kind}: {len(draft.items)} item(s), {len(draft.goals)} goal(s), {len(draft.questions)} open "
          f"question(s) written to {out}")
    print("Nothing is approved: read the folder, answer the open questions at the end of brief.md, fill in "
          "preflight.md, then run check_backlog.py check and approve it yourself.")
    return 0


def main():
    """Parse the command line and run the import."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="a Spec Kit feature folder, an OpenSpec change folder, or a BMAD PRD")
    parser.add_argument("--out", required=True, help="the empty folder to write the six project files into")
    parser.add_argument("--format", choices=FORMATS, help="the source's tool, when it cannot be told from the files")
    parser.add_argument("--architecture", help="a BMAD architecture file, when it is not beside the PRD")
    args = parser.parse_args()
    return run(args.source, args.out, args.format, args.architecture)


if __name__ == "__main__":
    sys.exit(main())
