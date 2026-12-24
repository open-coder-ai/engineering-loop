"""One attack round, one printed next step at a time: start, suspects, record each, prove the fixes, finish.

Run in the person's project. A fresh reader lists every way in it suspects; a fresh attacker turns each into a test
in a sealed copy, in the reader's order, eight at most in a round. A test that gets in, shown by the program's own
runs, is a finding and goes into the project's tests. Nothing else is reported as a fault: the rest is "tried, held",
"not proven", "not run" or "not tried", and none of it is called safe. At most two fix rounds.
"""
import argparse
import os
import shlex
import shutil
import sys
import time

import attack_box
import attack_proof
import attack_state
import attack_report
from attack_state import LIMITS, OPEN, Stop, load, next_step, record_folder, save, say
from loop_md import console_replace

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def start(top, args):
    """Open a round: the sealed copy and the change the reader reads."""
    record = load(top)
    if record["round"]:
        raise Stop("a round is open; run: next")
    inner = "."
    if args.folder:
        folder = os.path.realpath(args.folder)
        if not os.path.isdir(folder) or os.path.commonpath([folder, top]) != top:
            raise Stop(f"{args.folder} is not a folder of this project ({top}); only your own project is attacked")
        head = attack_box.git(top, "rev-parse", "HEAD").strip()
        inner = os.path.relpath(folder, top).replace(os.sep, "/")
        base, key = EMPTY_TREE, f"folder:{inner}@{head}"
    else:
        if args.base.startswith("-") or "://" in args.base:
            raise Stop("--base takes a commit of this project")
        base = attack_box.git(top, "rev-parse", "--verify", f"{args.base}^{{commit}}").strip()
        key = f"base:{base}"
    if key in record["done"]:
        raise Stop("this change has had its round; what stayed open is named in its report")
    files = attack_state.change_of(top, base, inner)
    if not files:
        print("nothing changed: nothing to attack.\nNext: nothing; the round is over")
        return
    work = attack_box.new_scratch()
    attack_box.copy_project(top, os.path.join(work, "copy"))
    with open(os.path.join(work, "changed.txt"), "w", encoding="utf-8", errors="replace") as handle:
        handle.write("".join(f"{name}\n" for name in files))
    record["round"] = {"key": key, "work": os.path.join(work, "copy"), "rounds": 0, "queue": None, "since": 0,
                       "tree": attack_proof.tree_of(top)}
    save(top, record)
    reason = attack_box.unavailable()
    say(record["round"], *([f"{attack_box.NOT_RUN}: {reason}. Tests are written and handed to you, not run."]
                           if reason else []))


def open_round(top):
    """Return (record, the open round)."""
    record = load(top)
    if not record["round"]:
        raise Stop("no round is open; run: start --base [commit] or start --folder [folder]")
    return record, record["round"]


def suspects(top, args):
    """Take the reader's reply, and the plan's promised protections, as the queue."""
    record, now = open_round(top)
    if now["queue"] is not None:
        raise Stop("the suspicions of this round are taken already")
    reply = attack_state.read_reply(attack_state.beside(now, "suspicions.json"))
    lines = attack_state.read_text(args.promised).splitlines() if args.promised else []
    promised = [" ".join(line.split()) for line in lines if line.strip()]
    now["queue"] = attack_state.queue_of(reply, promised)
    now["since"] = time.time()
    save(top, record)
    say(now, f"{len(now['queue']) - len(promised)} suspicions, {len(promised)} promised protections",
        f"at most {LIMITS['tried']} are tried, within {LIMITS['attack_seconds'] // 60} minutes; every other one is "
        "named as not tried")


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


def turn_of(now, number):
    """Return the entry whose turn it is, refusing another."""
    waiting = [entry for entry in now["queue"] or [] if entry["status"] in OPEN]
    if not waiting or waiting[0]["n"] != number:
        raise Stop(f"number {number} is not next; they are tried in order" if waiting else "nothing waits to be tried")
    return waiting[0]


def record_test(top, args):
    """Run one attack test and record what it showed."""
    record, now = open_round(top)
    late = attack_state.expire(now)
    if late:
        save(top, record)
        if all(entry["status"] not in OPEN or entry["n"] != args.number for entry in now["queue"]):
            return say(now, f"the round's budget is used: {late} not tried")
    entry = turn_of(now, args.number)
    if args.no_test:
        entry.update(status="not proven", attempted=True, note=f"no test made: {' '.join(args.no_test.split())[:300]}")
        attack_state.expire(now)
        save(top, record)
        return say(now, f"number {entry['n']}: not proven; it is named in the report, and not as a fault")
    if not args.test:
        raise Stop("name the test file, or --no-test with the reason")
    relative = args.test
    added = {other["test"] for other in now["queue"] if other["sha"]}
    touched = attack_proof.changed(top, now["tree"], lambda name: name not in added)
    if touched and not now["rounds"]:
        raise Stop(f"the project changed during the attack: {', '.join(touched[:10])}. The attacker writes only in "
                   "the copy; put these back")
    refused = attack_proof.refusal(top, now["work"], relative)
    source = os.path.join(now["work"], relative)
    entry["tries"] += 1
    entry["attempted"] = True
    if not refused:
        command = shlex.join(attack_proof.command_for(top, relative, "python3"))
        try:
            found, output = attack_proof.verdict(top, source, relative, sys.executable)
        except attack_box.Refused as error:
            entry.update(status="not run", test=relative, note=hand_over(top, source, relative, error, command))
            attack_state.expire(now)
            save(top, record)
            return say(now, f"number {entry['n']}: NOT RUN. {entry['note']}")
        if found == "proven":
            install(top, source, relative)
            entry.update(status="proven", test=relative, sha=attack_proof.digest(source),
                         note=command, output=attack_report.excerpt(output))
            attack_state.expire(now)
            save(top, record)
            return say(now, f"number {entry['n']}: GETS IN. The test is now {relative} ({command})")
        if found == "held":
            entry.update(status="held", test=relative)
            attack_state.expire(now)
            save(top, record)
            return say(now, f"number {entry['n']}: tried, held")
        refused = f"no proof: the runs did not show an attack and a passing honest case:\n{output[-1500:]}"
    if entry["tries"] >= LIMITS["tries"]:
        entry.update(status="not proven", note=f"{LIMITS['tries']} tests showed nothing either way")
    else:
        entry["status"] = "unclear"
    attack_state.expire(now)
    save(top, record)
    return say(now, f"number {entry['n']}: not taken (try {entry['tries']} of {LIMITS['tries']}): {refused}")


def prove(top, _args):
    """After a fix: each finding's same test must hold and its honest case pass."""
    record, now = open_round(top)
    broken = [entry for entry in now["queue"] or [] if entry["status"] == "proven"]
    if not broken:
        raise Stop("no proven finding is open")
    if now["rounds"] >= LIMITS["rounds"]:
        raise Stop(f"{LIMITS['rounds']} rounds are done; what is open is named by: finish")
    before = {**now["tree"], **{entry["test"]: entry["sha"] for entry in now["queue"] if entry["sha"]}}
    # a new test of the coder's is welcome; one that was there is not touched
    loosened = attack_proof.changed(top, before, lambda name: name in before and attack_proof.is_test(name))
    if loosened:
        raise Stop(f"a test was edited or removed: {', '.join(loosened)}. Put it back; the fix goes in product code")
    lines = []
    for entry in broken:
        try:
            found, output = attack_proof.verdict(top, os.path.join(top, entry["test"]), entry["test"], sys.executable)
        except attack_box.Refused as error:
            raise Stop(f"cannot prove the fix: {error}") from error
        if found == "held":
            entry["status"] = "closed"
            lines.append(f"number {entry['n']}: closed; the attack holds and the honest case passes")
        else:
            lines.append(f"number {entry['n']}: still open ({found}):\n{output[-1500:]}")
    now["rounds"] += 1
    save(top, record)
    return say(now, f"round {now['rounds']} of {LIMITS['rounds']}", *lines)


def finish(top, _args):
    """Close the round and print what the pull request says."""
    record, now = open_round(top)
    if now["queue"] is None:
        raise Stop("no suspicions were taken yet; run: next")
    for entry in now["queue"]:
        if entry["status"] in OPEN:
            entry.update(status="not tried", note="the round was closed first")
    print(attack_report.text(now))
    attack_box.drop(os.path.dirname(now["work"]))
    record["done"].append(now["key"])
    record["round"] = None
    save(top, record)
    print("Next: put the lines above in the pull request; a person merges")


def show(top, _args):
    """Print the next step again."""
    record = load(top)
    now = record["round"]
    if now and attack_state.expire(now):
        save(top, record)
    print(f"Next: {next_step(now) if now else 'run: start --base [commit] or start --folder [folder]'}")


def main(argv=None):
    """Run one step of the round in the project that holds the current folder."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    chosen = steps.add_parser("start").add_mutually_exclusive_group(required=True)
    chosen.add_argument("--base")
    chosen.add_argument("--folder")
    steps.add_parser("suspects").add_argument("--promised", help="a file of the plan's protections, one a line")
    one = steps.add_parser("record")
    one.add_argument("number", type=int)
    one.add_argument("test", nargs="?")
    one.add_argument("--no-test")
    for name in ("next", "prove", "finish"):
        steps.add_parser(name)
    console_replace()
    args = parser.parse_args(argv)
    actions = {"start": start, "suspects": suspects, "record": record_test, "next": show, "prove": prove,
               "finish": finish}
    try:
        actions[args.step](attack_box.project_top(os.getcwd()), args)
    except (Stop, attack_box.Refused) as error:
        print(f"stopped: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
