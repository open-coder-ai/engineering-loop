"""One whole run of the change: the old text of altered test files runs alone, and a red test near the change
delays the whole suite."""
import os
import re

import lean_facts_named as named
import lean_facts_near as near
import lean_facts_new as new
import lean_facts_old as old
import lean_facts_tree as trees
import lean_tests
from check_sizing import TEST_NAME, is_test
from gate_base import git
from loop_md import read_text


NEAR = 60  # seconds a near file gets ahead of the whole run; a slower one is left to that run


def texts_of(base_tree, base):
    """Return {path: text at the base} of the files that belong to the tests."""
    return {path: (trees.bytes_at(base_tree, base, path) or b"").decode("utf-8", "replace")
            for path in git(base_tree, "ls-files", "-z").split("\0") if path and trees.is_side(path)}


def plain(path, changed, texts, now_tree):
    """Say whether a side file is a test file that no other test leans on; what cannot be told is not."""
    name = os.path.basename(path)
    if not (path.endswith(named.PYTHON + named.SCRIPT) and TEST_NAME.match(name) and is_test(path)):
        return False
    text = texts.get(path) or read_text(os.path.join(now_tree, path))
    word = re.compile(rf"(?<![\w-]){re.escape(os.path.splitext(name)[0])}(?![\w-])")
    others = [body for other, body in texts.items() if other != path]
    others += [read_text(os.path.join(now_tree, other)) for other, kind in changed.items()
               if kind != "D" and other != path and trees.is_side(other)]
    return bool(new.HOLDS.search(text)) and not any(word.search(body) for body in others)


def alone(copies, probe, changed, texts, settings, now_tree):
    """Return {command number: the commands that run the old text of the altered test files alone}, or None when
    the whole copy with the old tests has to run."""
    side = [path for path in changed if trees.is_side(path)]
    altered = [path for path in side if changed[path] != "A"]
    hooked = any(os.path.basename(path) == "conftest.py" for path in side)  # an added one reaches old tests too
    if settings or hooked or not altered or not all(plain(path, changed, texts, now_tree) for path in altered):
        return None
    found, held = {}, set()
    for number, command in enumerate(copies.commands):
        recipe = lean_tests.recipe(command, probe)
        if lines := named.commands(command, recipe, altered):
            found[number] = lines
            held |= {path for path in altered if named.commands(command, recipe, [path])}
    return {"commands": found, "files": altered} if held == set(altered) else None


def one_of(file, files):
    """Say whether a result's file is one of these."""
    return bool(file) and any(path == file or path.endswith("/" + file) for path in files)


def joined(whole, extra, files):
    """Return one command's run of the change, with the altered files' results as their old text gave them."""
    tests = [one for one in whole["tests"] if not one_of(one["file"], files)]
    if not extra and len(tests) != len(whole["tests"]):
        return None
    if not all(run["read"] and run["ran"] for run in [whole, *extra]):
        return None
    tests += [one for run in extra for one in run["tests"]]
    loads = {key: err for key, err in whole["loads"].items() if not new.loaded_file(key, files)}
    loads.update({key: err for run in extra for key, err in run["loads"].items()})
    failed = sum(one["status"] == "fail" for one in tests)
    late = next((run for run in [whole, *extra] if run["end"] == "time"), None)
    red = next((run for run in extra if run["end"] == "fail"), None)
    if not red and whole["why"].startswith("exit "):
        red = whole
    end, why = ("time", late["why"]) if late else ("fail", f"{failed} failed, {len(loads)} not loaded") \
        if failed or loads else ("fail", red["why"]) if red else ("pass", "")
    return {**whole, "tests": tests, "loads": loads, "end": end, "why": why,
            "cut": any(run.get("cut") for run in [whole, *extra])}


def merged(copies, whole, probe, lone):
    """Return the old tests on the change as one Suite, from the change's whole run and the altered files' old text
    run alone; None when the two cannot be put together."""
    runs = []
    for number, run in enumerate(whole.runs):
        lines = lone["commands"].get(number)
        extra = copies.suite(probe, "the old text of the altered tests, alone", lines).runs if lines else []
        runs.append(joined(run, extra, lone["files"]))
    return old.Suite(runs) if all(runs) else None


def broken_near(copies, base, changed, texts, base_tree, probe):
    """Return the old tests near the change that run alone show broken: [(label, files)]."""
    found, slow = [], 0
    each, copies.budget.each = copies.budget.each, min(copies.budget.each, NEAR)
    try:
        for path in near.near(changed, texts):
            lines = copies.narrowed(probe, [path])
            if not lines or slow >= near.ENDLESS:
                continue
            logged = len(copies.log)
            now = copies.suite(probe, f"{path} on the change", lines).runs
            if not near.ended(now):
                slow += 1
                copies.ran.pop((probe, tuple(lines)))  # cut short here: it says nothing of the file
                del copies.log[logged:]  # and is no command that "did not end"
            elif any(run["end"] == "fail" for run in now):
                was = copies.suite(base_tree, f"{path} without the change", lines).runs
                found += old.compare(old.Suite(was), old.Suite(now), texts)[2]
    finally:
        copies.budget.each = each
    return found


def red_new(copies, tree, changed, read):
    """Say whether a test file the change brings is red when run alone."""
    for path in new.test_files(changed, read):
        lines = copies.narrowed(tree, [path])
        runs = copies.suite(tree, f"the new tests of {path} on the change", lines).runs if lines else []
        if new.red_tests(runs, [path], ()):
            return True
    return False


def red_near(copies, base, changed, now_tree, read):
    """Return (the facts' old_tests, the broken rows) when a test near the change is red, else None.

    `read`: a file's text in the change's copy. Nothing is said of the old tests as a whole: they did not run."""
    base_tree = copies.tree("base", base)
    settings = []
    probe = copies.tree("old-near", copies.commit, lambda tree: settings.extend(
        trees.old_tests_copy(tree, base, changed, copies.commands)))
    texts = texts_of(base_tree, base)
    broken = broken_near(copies, base, changed, texts, base_tree, probe)
    if not broken and not red_new(copies, now_tree(), changed, read):
        return None
    facts = {"state": "not-run", "why": "a test near the change is red, so the whole suite waits for the repair",
             "broken": [], "red_before": [], "changed": [], "settings": sorted(settings), "slow_before": False,
             "files": [], "missing": 0, "reasons": {}, "package": None}
    return facts, broken
