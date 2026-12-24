"""Load the attack cards: each group's signals file and the card file of each id that has one."""
import json
import os
import re
from collections import namedtuple

from select_checks_read import read_text

HERE = os.path.dirname(os.path.abspath(__file__))
SIGNALS = os.path.join(HERE, "attacks")
CARDS = os.path.normpath(os.path.join(HERE, "..", "skills", "rules", "attacks"))
ID = re.compile(r"[a-z0-9][a-z0-9-]*")
# the card's labelled lines, by who is handed them
FIELDS = {"coder": ("Build so",), "tester": ("Attack test",), "reviewer": ("How they get in", "Reviewer asks"),
          "person": ("In plain words",)}
Card = namedtuple("Card", "id group title weight paths words lines")


def card_lines(path):
    """Return (title, {label: text}) of a card file; raise ValueError when a line it must have is missing."""
    rows = read_text(path).splitlines()
    title = rows[0].removeprefix("# ").strip() if rows else ""
    found = {label: row.split(":", 1)[1].strip() for row in rows for labels in FIELDS.values() for label in labels
             if row.startswith(label + ":")}
    missing = [label for labels in FIELDS.values() for label in labels if not found.get(label)]
    if missing or not title:
        raise ValueError(f"card {os.path.basename(path)} lacks: {', '.join(missing) or 'its title'}")
    return title, found


def load(signals=SIGNALS, cards=CARDS):
    """Return every card that has both its signals and its file, by id; no folder of signals means no card."""
    found = {}
    names = sorted(os.listdir(signals)) if os.path.isdir(signals) else []
    for name in names:
        if not name.endswith(".json"):
            continue
        group = json.loads(read_text(os.path.join(signals, name)))
        for entry in group["cards"]:
            ident = entry["id"]
            if not ID.fullmatch(ident):
                raise ValueError(f"{name}: {ident!r} is not a card id")
            path = os.path.join(cards, ident + ".md")
            if ident in found:
                raise ValueError(f"{name}: the id {ident} is in two signals entries")
            if os.path.isfile(path):
                title, lines = card_lines(path)
                found[ident] = Card(ident, group["group"], title, entry["weight"], entry.get("paths", []),
                                    [re.compile(word) for word in entry.get("words", [])], lines)
    return [found[ident] for ident in sorted(found)]
