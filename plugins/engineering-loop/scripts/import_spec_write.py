"""Trace the draft's goals, close its open questions and write the six project files from the templates."""
import datetime
import os
import re

import loop_features
import loop_paths
from import_spec_common import TO_FILL, cell, clean, slug
from loop_md import read_text, stop

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_spec_templates")


def trace(draft):
    """Give every item a goal and every goal an item, asking about each guess (an item is W and its number)."""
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


def render(draft, branch=None):
    """Return {file name: text} of the six files a project folder holds, written from the templates."""
    name, branch = clean(draft.name), branch or f"project/{slug(draft.name)}"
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


def feature_names(draft, taken):
    """Return one feature name per item, from its title: valid, not reserved, not repeated in the draft; stop if taken.

    A title that gives no valid name (too short, reserved) becomes feature-N. The names are proposals: the person
    confirms them, and a name taken by a feature of the project is refused, never changed to a free one.
    """
    names = []
    for number, item in enumerate(draft.items, 1):
        base = loop_features.suggestion(clean(item["title"]))
        if not loop_paths.FEATURE_NAME.match(base) or loop_paths.reserved_name(base):
            base = f"feature-{number}"
        name, count = base, 1
        while name in names:
            count += 1
            name = f"{base[:46]}-{count}"
        if name in taken:
            stop(f"the feature name {name} (from the item '{clean(item['title'])}') is already a feature of this "
                 f"project, in {taken[name]}; rename the item in the source, a feature name is unique in a project")
        names.append(name)
    return names


def name_questions(draft, names):
    """Say each item by its feature name in the open questions the importers wrote with W IDs, and ask for the names."""
    draft.questions = [re.sub(r"\bW(\d{3})\b", lambda found: names[int(found.group(1)) - 1]
                              if 0 < int(found.group(1)) <= len(names) else found.group(0), text)
                       for text in draft.questions]
    if names:
        draft.ask("each item became a feature folder named from its title (" + ", ".join(names) + "); rename any "
                  "folder you want named otherwise before the first commit: the name is the id the loop runs by")


def render_features(draft, names):
    """Return {'name/feature.md': text} for each item: its block under a feature heading, After the one before."""
    rules = ", ".join(f"P{number}" for number in range(1, len(draft.rules) + 1)) or "none"
    decisions = ", ".join(f"D{number}" for number in range(1, len(draft.decisions) + 1)) or "none"
    found = {}
    for number, (name, item) in enumerate(zip(names, draft.items), 1):
        goals = ", ".join(f"G{index + 1}" for index in sorted(set(item["goals"]))) or "none"
        block = template(
            "item.md", ID=name, TITLE=clean(item["title"]) or name, GOAL=clean(item["goal"]) or TO_FILL,
            AFTER=names[number - 2] if number > 1 else "none", SIZE=str(max(1, item["size"])),
            MUST="\n".join(f"  - {clean(line)}" for line in item["must"] or [TO_FILL]),
            NOT_DOING="the scope of the other features", GOALS=goals, RULES=rules, DECISIONS=decisions)
        title = clean(item["title"]).replace("-->", "-- >")
        found[f"{name}/{loop_paths.FEATURE_FILE}"] = (
            f"# Feature: {name}\n<!-- Imported item: {title}. Confirm the name: the loop runs by it. -->\n"
            + block.split("\n", 1)[1].rstrip("\n") + "\n")
    return found


def render_split(draft, split):
    """Return {file name: text} of a layout-2 split: the five documents (no backlog.md) and its split.md."""
    files = render(draft, f"project/{split}")
    del files["backlog.md"]
    return {**files, loop_paths.SPLIT_FILE: "kind: project\n"}
