"""One attack round, one printed next step at a time: pick, record each attack test, prove the fixes, finish.

Run in the person's project. The attacker writes in a sealed copy; only its new test file comes out of it. A test
that gets in, shown by the program's own two runs, is a finding and goes into the project's tests; everything else is
"held", "not run" or a question for the security reader, never a finding. At most five cards and two fix rounds.
"""
import argparse
import os
import shlex
import shutil
import sys

import attack_box
import attack_proof
import attack_state
from attack_state import LIMITS, OPEN, Stop, card_of, load, next_step, record_folder, save, say
from loop_md import console_replace

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def pick(top, args):
    """Open a round: the cards of the change, and the sealed copy the attacker reads."""
    record = load(top)
    if record["round"]:
        raise Stop("a round is open; run: next")
    if args.folder:
        folder = os.path.realpath(args.folder)
        if not os.path.isdir(folder) or os.path.commonpath([folder, top]) != top:
            raise Stop(f"{args.folder} is not a folder of this project ({top}); only your own project is attacked")
        head = attack_box.git(top, "rev-parse", "HEAD").strip()
        base, key = EMPTY_TREE, f"folder:{os.path.relpath(folder, top)}@{head}"
    else:
        if args.base.startswith("-") or "://" in args.base:
            raise Stop("--base takes a commit of this project")
        base = attack_box.git(top, "rev-parse", "--verify", f"{args.base}^{{commit}}").strip()
        key = f"base:{base}"
    if key in record["done"]:
        raise Stop("this change has had its round; what stayed open is named in its report")
    lines = {reader: dict(attack_state.select(top, base, reader)) for reader in ("tester", "reviewer", "coder")}
    names = list(lines["tester"])[:LIMITS["cards"]]
    if not names:
        print("no card picked: nothing in this change calls for an attack test.\nNext: nothing; the round is over")
        return
    changed = [name for name in attack_box.git(top, "diff", "--name-only", "-z", base).split("\0") if name]
    if args.folder:
        inner = os.path.relpath(folder, top)
        changed = [name for name in changed if inner == "." or name.startswith(inner + "/")]
    work = attack_box.new_scratch()
    attack_box.copy_project(top, os.path.join(work, "copy"))
    record["round"] = {
        "key": key, "work": os.path.join(work, "copy"), "rounds": 0, "files": changed,
        "tree": attack_proof.tree_of(top),
        "cards": [{"id": name, "status": "new", "tries": 0, "test": "", "sha": "", "note": "",
                   **{reader: lines[reader].get(name, "") for reader in lines}} for name in names]}
    save(top, record)
    reason = attack_box.unavailable()
    say(record["round"], f"picked {len(names)} of at most {LIMITS['cards']} cards: {', '.join(names)}",
        *([f"{attack_box.NOT_RUN}: {reason}. Tests are written and handed to you, not run."] if reason else []))


def install(top, source, relative):
    """Add the proven test to the project: a new file, in a folder that is really inside it."""
    target = os.path.join(top, relative)
    parent = os.path.realpath(os.path.dirname(target))
    if os.path.lexists(target) or os.path.commonpath([parent, top]) != top:
        raise Stop(f"cannot add {relative}: it is there already or its folder leads out of the project")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(source, target)


def hand_over(top, source, relative, why, command):
    """Keep a test that could not be run where the person finds it; return the note."""
    held = os.path.join(record_folder(top), "hand", relative)
    os.makedirs(os.path.dirname(held), exist_ok=True)
    shutil.copyfile(source, held)
    return f"{why}; the test is {held}; on a machine you trust it with, run: {command}"


def record_test(top, args):
    """Run one attack test and record what it showed."""
    record = load(top)
    now = record["round"]
    if not now:
        raise Stop("no round is open; run: pick")
    card = card_of(now, args.card)
    if card["status"] not in OPEN:
        raise Stop(f"card {card['id']} is already recorded as {card['status']}")
    if args.suspect:
        card.update(status="question", note=" ".join(args.suspect.split())[:300])
        save(top, record)
        return say(now, f"{card['id']}: no proof, so no finding; kept as a question for the security reader")
    if not args.test:
        raise Stop("name the test file, or --suspect with the question")
    added = {item["test"] for item in now["cards"] if item["sha"]}
    touched = attack_proof.changed(top, now["tree"], lambda name: name not in added)
    if touched and not now["rounds"]:
        raise Stop(f"the project changed during the attack: {', '.join(touched[:10])}. The attacker writes only in "
                   "the copy; put these back")
    relative = args.test
    refused = attack_proof.refusal(top, now["work"], relative)
    source = os.path.join(now["work"], relative)
    card["tries"] += 1
    if not refused:
        command = shlex.join(attack_proof.command_for(top, relative, "python3"))
        try:
            found, output = attack_proof.verdict(top, source, relative, sys.executable)
        except attack_box.Refused as error:
            card.update(status="not run", test=relative, note=hand_over(top, source, relative, error, command))
            save(top, record)
            return say(now, f"{card['id']}: NOT RUN. {card['note']}")
        if found == "proven":
            install(top, source, relative)
            card.update(status="proven", test=relative, sha=attack_proof.digest(source))
            save(top, record)
            return say(now, f"{card['id']}: PROVEN, the attack gets in. The test is now {relative} ({command})")
        if found == "held":
            card.update(status="held", test=relative)
            save(top, record)
            return say(now, f"{card['id']}: tried, held")
        refused = f"no proof: the two runs did not show an attack and a passing honest case:\n{output[-1500:]}"
    if card["tries"] >= LIMITS["tries"]:
        card.update(status="question", note=f"{LIMITS['tries']} tests without proof; last: {refused[:200]}")
    else:
        card["status"] = "unclear"
    save(top, record)
    return say(now, f"{card['id']}: not taken (try {card['tries']} of {LIMITS['tries']}): {refused}")


def prove(top, _args):
    """After a fix: each finding's same test must hold and its honest case pass."""
    record = load(top)
    now = record["round"]
    broken = [card for card in (now or {}).get("cards", []) if card["status"] == "proven"]
    if not broken:
        raise Stop("no proven finding is open")
    if now["rounds"] >= LIMITS["rounds"]:
        raise Stop(f"{LIMITS['rounds']} rounds are done; what is open is named by: finish")
    before = {**now["tree"], **{card["test"]: card["sha"] for card in now["cards"] if card["sha"]}}
    # a new test of the coder's is welcome; one that was there is not touched
    loosened = attack_proof.changed(top, before, lambda name: name in before and attack_proof.is_test(name))
    if loosened:
        raise Stop(f"a test was edited or removed: {', '.join(loosened)}. Put it back; the fix goes in product code")
    lines = []
    for card in broken:
        try:
            found, output = attack_proof.verdict(top, os.path.join(top, card["test"]), card["test"], sys.executable)
        except attack_box.Refused as error:
            raise Stop(f"cannot prove the fix: {error}") from error
        if found == "held":
            card["status"] = "closed"
            lines.append(f"{card['id']}: closed; the attack holds and the honest case passes")
        else:
            lines.append(f"{card['id']}: still open ({found}):\n{output[-1500:]}")
    now["rounds"] += 1
    save(top, record)
    return say(now, f"round {now['rounds']} of {LIMITS['rounds']}", *lines)


def finish(top, _args):
    """Close the round and print what the pull request says."""
    record = load(top)
    now = record["round"]
    if not now:
        raise Stop("no round is open")
    words = {"closed": "found, proven and closed", "proven": "OPEN: proven, not closed", "held": "tried, held",
             "question": "question for the security reader (not proven)", "not run": "not run",
             "new": "not tried", "unclear": "not proven, not tried further"}
    print("## Attack round")
    for card in now["cards"]:
        detail = card["note"] if card["status"] in ("question", "not run") else card["test"]
        print(f"- {card['id']}: {words[card['status']]}{f' ({detail})' if detail else ''}")
    attack_box.drop(os.path.dirname(now["work"]))
    record["done"].append(now["key"])
    record["round"] = None
    save(top, record)
    print("Next: put the lines above in the pull request; a person merges")


def show(top, _args):
    """Print the next step again."""
    now = load(top)["round"]
    print(f"Next: {next_step(now) if now else 'run: pick --base [commit] or pick --folder [folder]'}")


def main(argv=None):
    """Run one step of the round in the project that holds the current folder."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    chosen = steps.add_parser("pick").add_mutually_exclusive_group(required=True)
    chosen.add_argument("--base")
    chosen.add_argument("--folder")
    one = steps.add_parser("record")
    one.add_argument("card")
    one.add_argument("test", nargs="?")
    one.add_argument("--suspect")
    for name in ("next", "prove", "finish"):
        steps.add_parser(name)
    console_replace()
    args = parser.parse_args(argv)
    actions = {"pick": pick, "record": record_test, "next": show, "prove": prove, "finish": finish}
    try:
        actions[args.step](attack_box.project_top(os.getcwd()), args)
    except (Stop, attack_box.Refused) as error:
        print(f"stopped: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
