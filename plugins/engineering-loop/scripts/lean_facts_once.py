"""What may spare a whole run, and what never may: a red old test near the change, a kept base, a change that hangs."""
import os
import shlex

import lean_facts_named as named
import lean_facts_near as near
import lean_facts_old as old
import lean_facts_tree as trees
import lean_tests
from gate_base import git

NEAR = 60  # seconds a near file gets ahead of the whole run; a slower one is left to that run


def texts_of(base_tree, base):
    """Return {path: text at the base} of the files that belong to the tests."""
    return {path: (trees.bytes_at(base_tree, base, path) or b"").decode("utf-8", "replace")
            for path in git(base_tree, "ls-files", "-z").split("\0") if path and trees.is_side(path)}


def differs(changed, settings):
    """Say whether the copy with the old tests is another tree than the change's."""
    return bool(settings) or any(trees.is_side(path) for path in changed)


def agrees(kept, suites):
    """Say whether the change's runs agree with a kept base in every test: none red, gone, newly skipped or newly
    run, and nothing that did not load."""
    was = kept.statuses()
    for suite in suites:
        if any(not run["read"] or run["end"] != "pass" or run["loads"] for run in suite.runs):
            return False
        now = suite.statuses()
        if any(now.get(key) != status for key, status in was.items()):
            return False
        if any(status != "pass" for key, status in now.items() if key not in was):
            return False
    return True


def near_line(command, tree, path):
    """Return the command that runs this one file with every option of `command` kept, or "" when there is none."""
    words = command.split()
    if words[:1] == ["cd"] or {"&&", "||", ";", "|"} & set(words):
        return ""
    for at, word in enumerate(words):
        rest = words[at + 1:]
        if os.path.basename(word) in ("pytest", "pytest.exe"):
            beside = [each for each in rest if not each.startswith("-") and os.path.exists(os.path.join(tree, each))]
            return f"{command} {shlex.quote(path)}" if path.endswith(".py") and not beside else ""
        if word == "unittest":
            if rest[:1] != ["discover"] or not path.endswith(".py") or any(
                    each.startswith(("-p", "--pattern")) for each in rest):
                return ""
            start = named.option(rest, "-s") or "."
            under = start in (".", "./") or path.startswith(start.rstrip("/") + "/")
            return f"{command} -p {shlex.quote(os.path.basename(path))}" if under else ""
    lines = named.commands(command, lean_tests.recipe(command, tree), [path])
    return lines[0] if len(lines) == 1 and lines[0].startswith(command + " ") else ""


def turned(was, now, texts):
    """Return the tests that passed in `was` and fail in `now`: [(label, files)]."""
    before = was.statuses()
    return [(old.label(now, key), old.file_of(key, texts)) for key, status in now.statuses().items()
            if status == "fail" and before.get(key) == "pass" and key[2] not in ("", "(exit code)")]


def broken_near(copies, changed, texts, base_tree, probe):
    """Return the old tests near the change that pass alone before it and fail alone on it: [(label, files)]."""
    found, slow = [], 0
    each, copies.budget.each = copies.budget.each, min(copies.budget.each, NEAR)
    try:
        for path in near.near(changed, texts):
            lines = [near_line(command, probe, path) for command in copies.commands]
            if not all(lines) or slow >= near.ENDLESS:
                continue
            logged = len(copies.log)
            now = copies.suite(probe, f"{path} on the change", lines)
            if not near.ended(now.runs):
                slow += 1
                copies.ran.pop((probe, tuple(lines)))  # cut short here: it says nothing of the file
                del copies.log[logged:]  # and is no command that "did not end"
            elif any(run["end"] == "fail" for run in now.runs):
                was = copies.suite(base_tree, f"{path} without the change", lines)
                found += turned(was, now, texts)
    finally:
        copies.budget.each = each
    return found


def red_near(copies, base, changed):
    """Return (the facts' old_tests, the broken rows) when an old test near the change is broken, else None.

    Nothing is said of the old tests as a whole: they did not run."""
    base_tree = copies.tree("base", base)
    settings = []
    probe = copies.tree("old-near", copies.commit, lambda tree: settings.extend(
        trees.old_tests_copy(tree, base, changed, copies.commands)))
    broken = broken_near(copies, changed, texts_of(base_tree, base), base_tree, probe)
    if not broken:
        return None
    facts = {"state": "not-run", "why": "a test near the change is red, so the whole suite waits for the repair",
             "broken": [], "red_before": [], "changed": [], "settings": sorted(settings), "slow_before": False,
             "files": [], "missing": 0, "reasons": {}, "package": None, "unsure": False, "unrun": []}
    return facts, broken


def quick(run):
    """Say whether a run ended in at most half of its limit."""
    return run["end"] != "time" and run["seconds"] <= run["limit"] / 2


def alone_again(copies, before, tree, what):
    """Return the change's runs of one copy, run once more with nothing beside them when the limit cut a command
    that took over half of it without the change."""
    suite = copies.suite(tree, what)
    slow = {run["line"] for run in before.runs if run["end"] != "time" and not quick(run)}
    if not any(run["end"] == "time" and run["ran"] and run["line"] in slow for run in suite.runs):
        return suite
    del copies.ran[(tree, ())]
    return copies.suite(tree, f"{what}, alone")


def hangs(copies, base):
    """Return (the commands that do not end on the change, those of which that is not known): each ended without
    it. It hangs only where it ended there in half the limit, in this check."""
    before = copies.ran.get((copies.tree("base", base), ()))
    ended = {run["line"]: run for run in before.runs if run["end"] != "time"} if before else {}
    changes = {tree for name, tree in copies.made.items() if name.startswith(("now", "old-"))}
    late = {run["line"] for (tree, lines), suite in copies.ran.items() if tree in changes and not lines
            for run in suite.runs if run["end"] == "time" and run["ran"] and run["line"] in ended}
    hung = {line for line in late if not copies.kept and quick(ended[line])}
    return sorted(hung), sorted(late - hung)
