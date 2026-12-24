"""What an attack round keeps: the card picker's answer, the record in git's folder, and the one next step."""
import json
import os
import subprocess
import sys

import attack_box
import attack_proof

LIMITS = attack_proof.LIMITS
SELECTOR = os.path.join(attack_box.HERE, "select_attacks.py")
RECORD = "engineering-loop-harden"
OPEN = ("new", "unclear")


class Stop(Exception):
    """The step is refused: the message says why."""


def select(top, base, reader):
    """Return the selector's cards for one reader: [(id, its line)]."""
    if not os.path.isfile(SELECTOR):
        raise Stop("no card picker (select_attacks.py) here, so no card is picked and nothing is attacked")
    done = subprocess.run([sys.executable, SELECTOR, "diff", "--base", base, "--for", reader, "--json"], cwd=top,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    try:
        found = json.loads(done.stdout)
        cards = found["cards"] if isinstance(found, dict) else found
        return [(str(card["id"]), " | ".join(value for key, value in card.items()
                                             if key != "id" and isinstance(value, str))) for card in cards]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Stop(f"the card picker did not answer (exit {done.returncode}): {done.stderr[:200]}") from error


def record_folder(top):
    """Return the folder of this project's record, inside git's own folder."""
    found = attack_box.git(top, "rev-parse", "--git-common-dir").strip()
    return os.path.join(os.path.realpath(os.path.join(top, found)), RECORD)


def load(top):
    """Return the record: the keys of finished rounds and the round now open."""
    try:
        with open(os.path.join(record_folder(top), "record.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {"done": [], "round": None}
    except ValueError as error:
        raise Stop("the record is not readable; a person decides what to do with it") from error


def save(top, record):
    """Write the record."""
    folder = record_folder(top)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "record.json"), "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=1)


def card_of(now, name):
    """Return the round's card of that id."""
    for card in now["cards"]:
        if card["id"] == name:
            return card
    raise Stop(f"{name} is not a card of this round ({', '.join(card['id'] for card in now['cards'])})")


def next_step(now):
    """Return the one thing to do now."""
    for card in now["cards"]:
        if card["status"] in OPEN:
            return (f"start a fresh attacker-agent for card `{card['id']}`. Give it the copy {now['work']}, the "
                    f"changed files ({', '.join(now['files'][:20]) or 'none'}) and this card: {card['tester']}. "
                    f"Then run: record {card['id']} [the test file's path inside the copy]")
    broken = [card for card in now["cards"] if card["status"] == "proven"]
    if broken and now["rounds"] < LIMITS["rounds"]:
        rows = "; ".join(f"`{card['id']}` test {card['test']}, build so: {card['coder']}" for card in broken)
        return (f"start a fresh coder session, give it only: {rows}. It changes product code, never a test. "
                "Then run: prove")
    return "run: finish"


def say(now, *lines):
    """Print what happened and the one next step."""
    for line in lines:
        print(line)
    print(f"Next: {next_step(now)}")
