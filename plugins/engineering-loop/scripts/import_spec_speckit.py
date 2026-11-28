"""Read a Spec Kit feature folder (spec.md, plan.md, tasks.md) into a Draft."""
import os
import re

from import_spec_common import Draft, bullets, clean, find, paragraph, sections, source_text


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
    spec = source_text(os.path.join(folder, "spec.md"), folder)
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
        plan = source_text(plan_path, folder)
        speckit_technical(plan, draft)
        draft.questions += [f"plan.md: {clean(text)}" for text in CLARIFY.findall(plan)
                            if f"plan.md: {clean(text)}" not in draft.questions]
    else:
        draft.ask("plan.md is missing: record the stack in decisions.md")
    tasks_path = os.path.join(folder, "tasks.md")
    phases = speckit_phases(source_text(tasks_path, folder)) if os.path.isfile(tasks_path) else []
    if not phases:
        draft.ask("tasks.md is missing or lists no task: each item's size is its number of Must lines, not an estimate")
    speckit_items(draft, stories, phases)
    return draft
