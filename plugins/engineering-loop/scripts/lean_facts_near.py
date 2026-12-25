"""A suite that did not end within its limit: the old test files near the change, each run alone on both sides."""
import os
import re

import lean_facts_old as old
import lean_facts_tree as trees
from check_sizing import is_test
from lean_facts_new import HOLDS, runs_on
from loop_md import clean_text

MOST = 8  # files run alone
ENDLESS = 2  # files that do not end alone, after which no more are tried


def ended(runs):
    """Say whether every one of these runs came to its end."""
    return all(run["end"] != "time" and run["ran"] for run in runs)


def near(changed, texts):
    """Return the old test files near the change, the nearest first; `texts`: {path: text at the base}.

    Altered or removed by the change, then named after a changed file, then naming one."""
    stems = {os.path.splitext(os.path.basename(path))[0] for path in changed if not trees.is_side(path)}
    stems -= {"", "__init__", "index", "main", "mod", "lib"}
    word = re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(stems)))})(?![\w-])") if stems else None
    ranked = []
    for path, text in texts.items():
        if not is_test(path) or not HOLDS.search(text):
            continue
        name = os.path.splitext(os.path.basename(path))[0]
        if path in changed:
            ranked.append((0, path))
        elif re.sub(r"^test_|[._](?:test|spec)$|Tests?$", "", name) in stems:
            ranked.append((1, path))
        elif word and word.search(text):
            ranked.append((2, path))
    return [path for _, path in sorted(ranked)[:MOST]]


def run(copies, changed, texts, base_tree, other):
    """Run each near file alone in the copy of the base and in `other`, the change with the old tests.

    Returns (the files that ran to their end on both, broken [(label, files)], red_before [label])."""
    before, after, ran, endless = [], [], [], 0
    for path in near(changed, texts):
        commands = copies.narrowed(base_tree, [path])
        if not commands or endless >= ENDLESS:
            continue
        was = copies.suite(base_tree, f"{path} without the change", commands).runs
        now = copies.suite(other, f"{path} on the change", commands).runs if ended(was) else []
        if not now:
            endless += 1
            continue
        before, after = before + was, after + now
        if ended(now):
            ran.append(path)
        else:
            endless += 1
    if not before:
        return ran, [], []
    _, _, broken, red_before = old.compare(old.Suite(before), old.Suite(after), texts)
    return ran, broken, red_before


def beside(copies, changed, texts, trees_of, suites, found):
    """When a command did not end: add to (broken, red_before) what the others show whole, then the near files.

    `trees_of`: (the copy of the base, of the change with the old tests); `suites`: their two Suites."""
    broken, red_before = list(found[0]), set(found[1])
    pairs = [pair for pair in zip(suites[0].runs, suites[1].runs) if ended(pair)]
    more = [old.compare(*(old.Suite(list(side)) for side in zip(*pairs)), texts)[2:]] if pairs else []
    alone, near_broken, near_red = run(copies, changed, texts, *trees_of)
    for rows, red in [*more, (near_broken, near_red)]:
        broken += [row for row in rows if row[0] not in {label for label, _ in broken}]
        red_before |= set(red)
    return alone, broken, sorted(red_before)


def seen(copies, base):
    """Return what to keep of the commands that did not end without the change: for which base, commands, limit."""
    late = [command for command, run in copies.late.items() if run["limit"] == copies.budget.each]
    return {"base": base, "commands": list(copies.commands), "limit": copies.budget.each, "late": late}


def known(copies, base, earlier):
    """Return {command: its run} of those an earlier check of this run saw not end, for the same base, commands and
    time limit: they are not waited for again. A changed limit in the settings file has them run anew."""
    held = (earlier or {}).get("slow_suite") or {}
    if held.get("base") != base or held.get("commands") != list(copies.commands) or \
            held.get("limit") != copies.budget.each:
        return {}
    limit = held["limit"]
    return {command: {"line": command, "end": "time", "limit": limit, "why": f"the tests did not end in {limit:g} s"}
            for command in held.get("late") or []}


def slow(copies, found, tree):
    """Put into old_tests what did run, when a run of every test did not end within its limit."""
    whole = [run for key, suite in copies.ran.items() if not key[1] for run in suite.runs]
    late = next((run for run in [*copies.late.values(), *whole] if run["end"] == "time"), None)
    alone = found.pop("alone", [])
    if not late or found["state"] == "pass":  # the old tests ran whole on the change all the same
        return
    files = {result["file"] for run in runs_on(copies, tree)[0] if ended([run]) for result in run["tests"]}
    held = [run for key, suite in copies.ran.items() if key == (tree, ()) for run in suite.runs]
    found["slow"] = {"seconds": round(late["limit"]), "old": [clean_text(path)[:300] for path in alone],
                     "whole": [clean_text(run["line"])[:300] for run in held if ended([run])],
                     "new": [clean_text(path)[:300] for path in sorted(files - set(alone) - {""})]}
