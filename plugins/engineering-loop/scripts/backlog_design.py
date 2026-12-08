"""Print what a backlog item is handed from design.md: its screens, their Components rows, the Visual language."""
import json
import os
import re
import stat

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


# a word of the Visual language that could be a dotted token name: letters, digits, _ - $ and . only, so any other
# character (a slash, a dash of any kind, a quote, a plus, a zero-width space) ends a word
NAME_RUN = re.compile(r"[\w$.-]+")
VALUE_SHOWN = 200  # characters of a token's value printed


def token_lines(backlog, folder, visual):
    """Return the '## Tokens' lines for a design.tokens.json beside design.md, or [] when there is none to hand over.

    The path always; then each token whose dotted name the Visual language text writes, with its type and value. One
    pass over the text: each word is looked up in the set of names, so the time grows with the file and the text, not
    with their product. A name with any character but letters, digits, _ - $ in it (a space, a slash, a plus) is never
    found that way (it is still in the file). A file that does not parse lists the path alone: `check` refuses it.
    """
    path = os.path.join(folder, backlog.TOKENS)
    try:
        regular = stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return []
    if not regular:
        return []
    lines = ["## Tokens", f"{path} (shape checked by check_backlog.py, not read for use in a screen)"]
    try:
        root = json.loads(backlog.read_bytes(path, backlog.TOKEN_CAP, "a token file").decode("utf-8-sig"),
                          parse_constant=backlog.not_json_constant, object_pairs_hook=backlog.no_repeated_key)
        tokens, _, _ = backlog.token_walk(root)
    except (ValueError, RecursionError, AttributeError):
        return lines + [""]
    by_name = {}
    for key, value in tokens.items():
        by_name.setdefault(".".join(key), value)
    wanted = {word.rstrip(".") for word in NAME_RUN.findall(visual)} & by_name.keys()
    for name in sorted(wanted):
        node, kind = by_name[name]
        text = json.dumps(node["$value"], ensure_ascii=False, separators=(",", ":"))
        lines.append(f"- {backlog.shown(name)}: {kind or 'no type'} {backlog.shown(text[:VALUE_SHOWN])}"
                     + ("..." if len(text) > VALUE_SHOWN else ""))
    return lines + [""]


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
    visual = "\n".join(section(text, "Visual language")).strip()
    print(visual + "\n")
    tokens = token_lines(backlog, folder, visual)
    if tokens:
        print("\n".join(tokens))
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
