"""The tests the change brings, named or not: each one red on the change, and each command that ends red unexplained."""
import os
import re

import lean_facts_red as red
import lean_facts_tree as trees

HOLDS = re.compile(r"\bdef test|\b(?:it|test|describe)(?:\.\w+)*\(|\bfunc Test|#\[(?:\w+::)*test\]|"
                   r"\bfunction test|\b(?:it|test)\s+['\"]")
TAIL, WIDE = 3, 300  # how many of a failure's last lines are said, and how long they may be


def tail(text):
    """Return the last lines of a failure's text, as one line."""
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return " · ".join(lines[-TAIL:])[-WIDE:]


def label(result):
    """Return a result's test as facts name it."""
    name = "::".join([*result["path"], result["name"]])
    return f"{result['file']}::{name}" if result["file"] else name


def loaded_file(key, files):
    """Return the changed test files a runner's load error is about: a path, a module's name, or go's folder."""
    return [path for path in files if key in (path, os.path.dirname(path))
            or path.endswith(".py") and (path[:-3].replace("/", ".") == key or path[:-3].replace("/", ".")
                                         .endswith("." + key))]


def test_files(changed, read):
    """Return the test files the change adds or alters that hold a test."""
    return sorted(path for path, kind in changed.items()
                  if kind != "D" and trees.is_side(path) and HOLDS.search(read(path)))


def runs_on(copies, tree):
    """Return the runs made so far in one copy, and whether every test command ran there whole."""
    suites = {key: suite for key, suite in copies.ran.items() if key[0] == tree}
    runs = {id(run): run for suite in suites.values() for run in suite.runs}
    return list(runs.values()), (tree, ()) in suites


def ended(runs):
    """Say whether none of these runs was ended at a time limit."""
    return all(run["end"] != "time" for run in runs)


def red_tests(runs, files, known):
    """Return {label: why} of the failing tests of these files, what was broken or red before left out."""
    found = {}
    for run in runs:
        for result in run["tests"]:
            here = [path for path in files if result["file"] in (path, os.path.dirname(path))
                    or result["file"] and path.endswith("/" + result["file"])]
            if result["status"] == "fail" and here and label(result) not in known:
                found[label(result)] = (here[0], tail(result["err"]))
        for key, err in run["loads"].items():
            for path in loaded_file(key, files):
                if path not in known:
                    found[path] = (path, tail(err))
    return found


def unexplained(run, listed, before):
    """Say whether a command ended red on the change for a reason no listed test gives.

    `listed`: the labels and files already said; `before`: the lines of the commands that ended red without the change.
    """
    if run["end"] != "fail" or run.get("outside") or run["why"] == "no tests ran":
        return False
    failing = [label(result) for result in run["tests"] if result["status"] == "fail"]
    failing += [key for key in run["loads"]]
    if failing:
        return any(name not in listed and not any(name.replace(".", "/") in one for one in listed)
                   for name in failing)
    return run["line"] not in before and not any(f"`{run['line']}`" in one for one in listed)


def said_of(run, listed):
    """Return why a command ended red: the failing tests nothing else names, then its last lines."""
    names = [label(result) for result in run["tests"] if result["status"] == "fail" and label(result) not in listed]
    return " · ".join(filter(None, [", ".join(names[:3]), tail(run["out"]) or run["why"]]))


def counted(runs, files, texts):
    """Return how many tests of these files the change adds or changes; None when no runner named one."""
    seen, named = set(), False
    for run in runs:
        for result in run["tests"]:
            for path in files:
                if not (result["file"] == path or result["file"] and path.endswith("/" + result["file"])
                        or result["file"] == os.path.dirname(path)):
                    continue
                named = True
                chain = [*result["path"], result["name"]]
                body, old = red.text_of(path, texts[0](path), chain), texts[1](path)
                if body is not None and (not old or red.text_of(path, old, chain) != body):
                    seen.add(label(result))
    return len(seen) if named or not files else None


def cover(copies, tree, files, stopped):
    """See that every test command ran whole on the change: a test can fail only beside the others. Where a file's
    run did not end, run each other file that no run there has held, alone."""
    runs, whole = runs_on(copies, tree)
    if not files or whole and ended(runs):
        return
    if not whole and not stopped and not copies.early and ended(copies.suite(tree, "every test on the change").runs):
        return
    held = {result["file"] for run in runs_on(copies, tree)[0] if run["end"] != "time" for result in run["tests"]}
    for path in files:
        if path in stopped or any(path == one or path.endswith("/" + one) for one in held if one):
            continue
        if commands := copies.narrowed(tree, [path]):
            copies.suite(tree, f"the new tests of {path} on the change", commands)


def again(copies, files, suspects):
    """Run once more, alone, what looked red: ({label: why} still red in these files, the whole runs or [])."""
    tree = copies.tree("now-again", copies.commit)
    runs = []
    for path in sorted({path for path, _ in suspects.values()}):
        commands = copies.narrowed(tree, [path])
        runs += copies.suite(tree, f"the red tests of {path}, alone", commands or None).runs
    silent = any(run["end"] == "time" or not run["ran"] for run in runs)
    still = red_tests(runs, files, ())
    return {name: held for name, held in suspects.items() if name in still or silent}


def check(copies, changed, texts, trees_of, old, stopped):
    """Return the facts' new_tests: {"count", "red": [{"test", "why"}], "errors": [{"command", "why"}]}.

    `texts`: two readers, the change's and the base's; `trees_of`: (the copy of the change, of the base);
    `old`: the facts' old_tests, its names not yet cleaned; `stopped`: the files whose run did not end.
    """
    tree, base = trees_of
    files = test_files(changed, texts[0])
    cover(copies, tree, files, stopped)
    runs, _ = runs_on(copies, tree)
    before, _ = runs_on(copies, base)
    known = set(old["broken"]) | set(old["red_before"]) | {key for run in before for key in run["loads"]}
    needs = {name for run in runs for name in run.get("lacks", {})}  # could not run in a clean copy: said as that
    known |= needs | {path for name in needs for path in loaded_file(name, files)}
    suspects = red_tests(runs, files, known)
    if suspects:
        suspects = again(copies, files, suspects)
    listed = known | set(suspects)  # red beside the others and green alone is not explained: the whole runs again
    red_before = {run["line"] for run in before if run["end"] == "fail"}
    errors = []
    if not copies.early and any(unexplained(run, listed, red_before) for run in runs):
        whole = copies.suite(copies.tree("now-whole", copies.commit), "every test on the change, once more")
        judged = [run for run in whole.runs if run["end"] != "time"]
        if not ended(whole.runs):  # too slow to say it: a red of the first runs that names no test to run alone stands
            judged += [run for run in runs if not run["loads"]
                       and all(result["status"] != "fail" for result in run["tests"])]
        errors = [{"command": run["line"], "why": said_of(run, listed)}
                  for run in judged if unexplained(run, listed, red_before)]
    return {"count": counted(runs, files, texts), "errors": errors,
            "red": [{"test": name, "why": why} for name, (_, why) in sorted(suspects.items())]}


def unsaid_points(rows, found):
    """Take "shown" from every point while something the change brings is red: nothing is done then."""
    names = [row["test"] for row in found["red"]] + [f"`{row['command']}`" for row in found["errors"]]
    for row in rows:
        if names and row["state"] == "shown":
            row.update(state="not-shown", why=f"{names[0]} is red on the change")

