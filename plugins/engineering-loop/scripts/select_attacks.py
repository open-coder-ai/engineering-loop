"""Pick at most five attack cards from a task's plan or diff, each with the file and line that picked it."""
import argparse
import json
import os
import sys

import select_attacks_scan as scan
from loop_md import console_replace, stop
from select_attacks_cards import CARDS, FIELDS, SIGNALS, load
from select_checks_read import ROOTS

MOST = 5


def ranked(cards, hits):
    """Return the picked cards, heaviest first, then by how many signals matched, then by id; at most five."""
    picked = [(card, hits[card.id]) for card in cards if card.id in hits]
    picked.sort(key=lambda pair: (-pair[0].weight, -len(pair[1]["signals"]), pair[0].id))
    return picked[:MOST]


def as_data(picked):
    """Return the picked cards as `--json` prints them."""
    return [{"id": card.id, "title": card.title, "weight": card.weight, "picked_by": list(hit["by"]),
             "text": {"plain" if reader == "person" else reader:
                      "\n".join(f"{label}: {card.lines[label]}" for label in labels)
                      for reader, labels in FIELDS.items()}}
            for card, hit in picked]


def as_text(picked, reader):
    """Return what a reader is handed: each card's title, what picked it and that reader's lines only."""
    if not picked:
        return "attack cards: none"
    out = [f"attack cards: {len(picked)}"]
    labels = FIELDS[reader] if reader else [label for names in FIELDS.values() for label in names]
    for card, hit in picked:
        name, line = hit["by"]
        where = f"{name}:{line}" if line else f"{name} (its name)"
        out.append(f"- {card.id}: {card.title}; picked by {where}")
        out += [f"  {label}: {card.lines[label]}" for label in labels]
    return "\n".join(out)


def main(argv=None):
    """Print the cards of `plan` or `diff`; exit 0 when done, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pln = commands.add_parser("plan", help="the cards a plan's task, or any text, calls for")
    pln.add_argument("plan", help="path to plan.md, or another text such as the request")
    pln.add_argument("--task", help="one task ID, for example T01 (default: the whole file)")
    pln.set_defaults(lines=scan.of_plan)
    dif = commands.add_parser("diff", help="the cards the lines a diff adds call for")
    dif.add_argument("--base", required=True, help="the commit the task started from")
    dif.add_argument("--head", help="the last commit; omit to compare the working tree")
    dif.set_defaults(lines=scan.of_diff)
    for sub in (pln, dif):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--for", dest="reader", choices=tuple(FIELDS), help="print only this reader's lines")
        sub.add_argument("--json", action="store_true", help="print the cards as a JSON list")
        sub.add_argument("--signals", default=SIGNALS, help="folder of the signals files")
        sub.add_argument("--cards", default=CARDS, help="folder of the card files")
    args = parser.parse_args(argv)
    ROOTS.append(os.path.realpath(args.repo))
    try:
        cards = load(args.signals, args.cards)
        hits, notes = args.lines(args, cards) if cards else ({}, [])
        picked = ranked(cards, hits)
    except Exception as error:  # noqa: BLE001 - a selector bug is "cannot check", never an empty answer
        stop(f"attack cards: cannot check: {type(error).__name__}: {error}")
    for note in notes:
        print(note, file=sys.stderr)
    print(json.dumps(as_data(picked), ensure_ascii=False) if args.json else as_text(picked, args.reader))
    return 0


if __name__ == "__main__":
    sys.exit(main())
