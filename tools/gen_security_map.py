"""Write docs/security-map.md from tools/security_map.json (--check: fail when the page differs)."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "security_map.json")
PAGE = os.path.join(ROOT, "docs", "security-map.md")
HEAD = """# Security map

Generated from `tools/security_map.json` by `tools/gen_security_map.py`; edit the data, not this page.

**Nothing in the product reads these cards yet.** No skill, prompt or agent is handed one. This page says what the
store of cards covers, not what a run of the plugin checks. In a test, a cheap reader handed cards found fewer real
holes than without them.

Every entry of the public catalogues below, with the attack cards that answer it
(`plugins/engineering-loop/skills/rules/attacks/`) or the reason there is none. A card here does not mean that any
code is safe.
"""


def load(path=DATA):
    """Return the data file: the catalogues, and the cards beyond them."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def row(entry):
    """Return one table row: the cards, what they leave out, or why there is no card."""
    cards = ", ".join(f"`{ident}`" for ident in entry.get("cards", [])) or "none"
    said = entry.get("why") or entry.get("rest") or ""
    return f"| {entry['id']} | {entry['name']} | {cards} | {said} |"


def render(data):
    """Return the page."""
    out = [HEAD]
    for found in data["catalogues"]:
        entries = found["entries"]
        covered = sum(1 for entry in entries if entry.get("cards"))
        out += [f"## {found['name']}", "",
                f"Source: <{found['source']}>, read {found['read']}. {covered} of {len(entries)} entries have a card.",
                "", "| Entry | What it is | Cards | Left out, or why none |", "| --- | --- | --- | --- |",
                *map(row, entries), ""]
    beyond = data["beyond"]
    out += ["## Cards beyond these catalogues", "", f"{beyond['why']} "
            + ", ".join(f"`{ident}`" for ident in beyond["cards"]) + ".", ""]
    return "\n".join(out)


def main(argv=None):
    """Write the page, or with --check exit 1 when the file on disk is not what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if the page is out of date")
    args = parser.parse_args(argv)
    text = render(load())
    try:
        with open(PAGE, encoding="utf-8", newline="") as handle:
            current = handle.read().replace("\r\n", "\n")
    except OSError:
        current = None
    if args.check:
        print("security map: " + ("current" if current == text else "out of date: run tools/gen_security_map.py"))
        return 0 if current == text else 1
    if current != text:
        with open(PAGE, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print("security map: written" if current != text else "security map: already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
