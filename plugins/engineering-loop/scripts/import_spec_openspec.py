"""Read an OpenSpec change folder (proposal.md, design.md, tasks.md, specs/) into a Draft."""
import os
import re

from import_spec_common import (
    BULLET, CHECKBOX, LIMIT, TO_FILL, Draft, bullets, clean, find, first_sentence, linked, paragraph, sections,
    significant, source_files, source_text)


DELTA = re.compile(r"^(ADDED|MODIFIED|REMOVED)\s+Requirements", re.IGNORECASE)


def openspec_requirements(folder, draft):
    """Return [(domain, name, text, scenario lines)] for each added or modified requirement of the delta specs."""
    found = []
    specs = os.path.join(folder, "specs")
    for path in [] if linked(specs) else source_files(specs, lambda name: name == "spec.md"):
        domain = os.path.basename(os.path.dirname(path))
        text = source_text(path, folder)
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
                    title = clean(re.sub(r"^Scenario:\s*", "", scenario))
                    scenarios.append(f"{title}: " + ", ".join(steps))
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
    proposal = source_text(os.path.join(folder, "proposal.md"), folder)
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
        for name, body in sections(source_text(design_path, folder), 3):
            if name.lower().startswith("decision:"):
                draft.decisions.append((clean(name[len("decision:"):]), first_sentence(paragraph(body)) or TO_FILL))
    else:
        draft.ask("design.md is missing: record the technical choices in decisions.md")
    requirements = openspec_requirements(folder, draft)
    draft.goals = [f"{domain}: {name}" + (f" - {first_sentence(text)}" if text else "")
                   for domain, name, text, _ in requirements]
    tasks_path = os.path.join(folder, "tasks.md")
    groups = openspec_groups(source_text(tasks_path, folder)) if os.path.isfile(tasks_path) else []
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
