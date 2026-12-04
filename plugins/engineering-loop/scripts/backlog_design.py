"""Print what a backlog item is handed from design.md: its screens, their Components rows, the Visual language."""
import os
import re

import loop_paths
from loop_md import section, stop, table_rows

DESIGN = "design.md"


def read_text(path):
    """Return the file's text, or stop (exit 2) when it cannot be read or is not UTF-8."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError) as error:
        stop(f"cannot read {path}: {getattr(error, 'strerror', None) or 'not valid UTF-8 text'}")


def screen_blocks(lines):
    """Return {screen ID: the section's lines, heading first} for each '## S..' section, ended by any '#' or '##'."""
    blocks, current = {}, None
    for line in lines:
        if re.match(r"^#{1,2}\s", line):
            head = re.match(r"^##\s+(S[-_.]?\d[\w.-]*?):?(?:\s|$)", line, re.IGNORECASE)
            current = blocks.setdefault(head.group(1), []) if head else None
        if current is not None:
            current.append(line)
    return blocks


def component_lines(lines, screens):
    """Return the Components table's header lines and the rows whose 'Where used' cell names one of the screens."""
    rows = [line.strip() for line in lines if line.strip().startswith("|")]
    named = re.compile(r"\b(?:" + "|".join(re.escape(each) for each in screens) + r")\b")
    used = [row for row, cells in zip(rows[2:], table_rows(lines)) if len(cells) > 1 and named.search(cells[1])]
    return rows[:2] + used if used else []


def item_screens(backlog, folder, item):
    """Return the screen IDs the item names in backlog.md, or stop when the item is not in the backlog."""
    items = backlog.parse_items(read_text(os.path.join(folder, "backlog.md")))
    found = [fields for token, _, fields, _ in items if token.upper() == item.upper()]
    if not found:
        stop(f"backlog.md has no item {item}")
    value = found[0].get("Screens", "").split("<!--")[0].strip().strip("`").strip()
    return [] if backlog.is_empty(value) else list(dict.fromkeys(backlog.words(value)))


def feature_screens(backlog, folder, feature):
    """Return the screen IDs a feature names in its feature.md, or stop when the split has no such feature."""
    if not loop_paths.FEATURE_NAME.match(feature):
        stop(f"{feature!r} is not a feature name")
    if not os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE)):
        stop(f"{folder} is not a split ({loop_paths.SPLIT_FILE} is missing)")
    target = os.path.join(folder, feature, loop_paths.FEATURE_FILE)
    if feature not in loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE):
        stop(f"{folder} has no feature {feature}")
    value = backlog.parse_feature(feature, read_text(target))[2].get("Screens", "")
    value = value.split("<!--")[0].strip().strip("`").strip()
    return [] if backlog.is_empty(value) else list(dict.fromkeys(backlog.words(value)))


def show(backlog, path, item, feature=None):
    """Print the item's or feature's design text; 1 when it names a screen design.md lacks; stop (2) with no design."""
    folder = os.path.abspath(path) if feature else backlog.folder_of(path)
    item = feature or item
    target = os.path.join(folder, DESIGN)
    if not os.path.isfile(target):
        stop(f"{folder} has no {DESIGN}: an item run in it takes nothing from a design")
    screens = feature_screens(backlog, folder, feature) if feature else item_screens(backlog, folder, item)
    text = re.sub(r"<!--.*?-->", "", read_text(target), flags=re.DOTALL)
    blocks = screen_blocks(text.splitlines())
    missing = [each for each in screens if each not in blocks]
    if missing:
        print(f"design: {item} names {', '.join(missing)}, which {DESIGN} has no section for")
        return 1
    if not screens:
        print(f"design: {item} names no screens ('Screens: none'): nothing from {DESIGN} is handed over")
        return 0
    print(f"design: {item} is handed {', '.join(screens)} from {DESIGN}\n")
    print("## Visual language")
    print("\n".join(section(text, "Visual language")).strip() + "\n")
    print("## Components used")
    print("\n".join(component_lines(section(text, "Components"), screens)) or "none names these screens")
    print()
    for screen in screens:
        print("\n".join(blocks[screen]).strip() + "\n")
    print("## Mocks")
    parts = {token: parts for token, parts in backlog.screen_sections(text.splitlines())}
    for screen in screens:
        mock = next((line.strip().lstrip("-* ").strip("` ") for line in parts[screen].get("mock", [])
                     if line.strip()), "none")
        print(f"- {screen}: {mock}")
    return 0
