"""The old tests of a lean run: their old text run without the change and on it, and what broke said."""
import os

import lean_facts_lacks as lacks
import lean_facts_near as near
import lean_facts_old as old
import lean_facts_once as once
import lean_facts_origin as origin
import lean_facts_collected as collected
import lean_facts_tree as trees
import lean_kinds as kinds
from loop_md import read_text


def old_tests(copies, base, changed, now_tree, endless):
    """Return (the facts' old_tests, the broken rows with their files).

    The whole runs go side by side: the base unless one is kept, the old text on the change, and the change as it
    is where that is another tree. A kept base counts only when those runs agree with it in every test."""
    base_tree = copies.tree("base", base)
    settings, known = [], len(trees.COLLECTED)
    probe = copies.tree(f"old-{known}", copies.commit, lambda tree: settings.extend(
        trees.old_tests_copy(tree, base, changed, copies.commands)))
    texts = once.texts_of(base_tree, base)
    other = probe if endless or old.needs_own_run(changed, settings) else now_tree()  # a test more: one run serves
    sides = [(other, "the old tests on the change" if other == probe else "every test on the change")]
    if other == probe and once.differs(changed, settings):
        sides.append((now_tree(), "every test on the change"))
    kept = None if (base_tree, ()) in copies.ran else copies.kept
    if not kept:
        sides.insert(0, (base_tree, "the old tests without the change"))
    results = copies.side_by_side(sides)
    if kept and once.agrees(old.Suite(kept), results):
        before = copies.ran[(base_tree, ())] = old.Suite(kept)
    else:
        before = copies.suite(base_tree, "the old tests without the change")
        copies.kept = None
    trees.COLLECTED |= collected.files(before.runs, base_tree, changed)
    if len(trees.COLLECTED) > known:  # the old text of these is the one to run
        return old_tests(copies, base, changed, now_tree, endless)
    again = [once.alone_again(copies, before, *side) for side in sides if side[0] != base_tree]
    after = again[0]
    if other != probe and once.differs(changed, settings) and any(run["end"] == "time" for run in after.runs):
        after = copies.suite(probe, "the old tests on the change")  # what hangs may be new: the old ones run too
    state, why, broken, red_before = old.compare(before, after, texts)
    ended = all(run["end"] != "time" for run in [*before.runs, *after.runs])
    slow_before = any(run["end"] == "time" for run in before.runs)
    if ended and red_before:  # runs at once can clash (a port, a database): run alone again
        before = copies.suite(copies.tree("base-again", base), "the old tests without the change, alone")
        copies.ran[(base_tree, ())] = before  # the one to keep for later checks
    if ended and (broken or state == "not-run"):
        again = copies.tree(f"old-again-{known}", copies.commit, lambda tree: trees.old_tests_copy(
            tree, base, changed, copies.commands))
        after = copies.suite(again, "the old tests on the change, alone")
    if ended and (red_before or broken or state == "not-run"):
        state, why, broken, red_before = old.compare(before, after, texts)
    alone, unended = [], False
    if any(run["end"] == "time" for run in [*before.runs, *after.runs]):  # the files near the change, alone
        alone, broken, red_before = near.beside(copies, changed, texts, (base_tree, probe), (before, after),
                                                (broken, red_before))
        state, unended = "fail" if broken else "not-run", True
    facts = {"state": state, "why": why, "broken": [], "red_before": red_before, "changed": [],
             "alone": alone, "unended": unended, "settings": sorted(settings), "slow_before": slow_before,
             "files": old.file_notes(changed, settings, broken, state, after),
             "missing": origin.missing(copies.ctx.repo, base_tree),
             "reasons": kinds.red_reasons(before, old.label), "package": None}
    lacks.leave_out(facts, before)
    if broken or state != "pass":
        facts["package"] = kinds.missing_package(before, after, reader(probe), probe)
    return facts, broken


def spelled(tree, path):
    """Say whether a file is there under exactly this spelling: Windows and macOS find client.py as Client.py."""
    folder = tree
    for part in path.replace("\\", "/").split("/"):
        if part not in ("", ".", "..") and part not in os.listdir(folder):
            return False
        folder = os.path.join(folder, part)
    return True


def reader(tree):
    """Return a function giving a file's text in a copy, "" when it has none under that name."""
    def read(path):
        where = os.path.join(tree, path)
        return read_text(where) if os.path.isfile(where) and spelled(tree, path) else ""
    return read
