"""What counts as an attack test, and what counts as proof: no proof, no finding.

A test is a new file in the project's test framework. Its attack case prints `ATTACK-RAN:<mark>` first and
`ATTACK-GOT-IN:<mark>` when the attack gets in; the honest look-alike prints `HONEST-OK:<mark>` when it passes. The
mark is new for every run and reaches the test in ATTACK_MARK, so a quoted source line is never taken for a print.
The program runs the test itself, on a fresh copy of the project with only that file added.
"""
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil

import attack_box

with open(os.path.join(attack_box.HERE, "attack_round.json"), encoding="utf-8") as _handle:
    DATA = json.load(_handle)
LIMITS = DATA["limits"]
RAN, GOT_IN, HONEST = "ATTACK-RAN", "ATTACK-GOT-IN", "HONEST-OK"


def is_test(relative):
    """Say whether a path is named like a test of a framework listed."""
    return any(re.search(item["name"], relative) for item in DATA["frameworks"])


def packages(top):
    """Return the names package.json lists as dependencies."""
    try:
        with open(os.path.join(top, "package.json"), encoding="utf-8") as handle:
            found = json.load(handle)
        return set(found.get("dependencies", {})) | set(found.get("devDependencies", {}))
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def command_for(top, relative, python):
    """Return the one command that runs this test file, chosen here from the listed frameworks and by nobody else."""
    for item in DATA["frameworks"]:
        if not re.search(item["name"], relative):
            continue
        if item.get("needs_module") and importlib.util.find_spec(item["needs_module"]) is None:
            continue
        if item.get("needs_package") and item["needs_package"] not in packages(top):
            continue
        words = {"__PYTHON__": python, "__FILE__": relative, "./__DIR__": "./" + (os.path.dirname(relative) or "."),
                 "__MODULE__": relative[:-3].replace("/", ".")}
        return [words.get(word, word) for word in item["command"]]
    return None


def refusal(top, work, relative):
    """Return why the file at work/relative is not taken as an attack test, or ""."""
    clean = os.path.normpath(relative).replace(os.sep, "/")
    if clean != relative or relative.startswith(("../", "/", "-")) or attack_box.left_out(relative):
        return "name the test by its path inside the copy"
    path = os.path.join(work, relative)
    if os.path.realpath(path) != os.path.join(os.path.realpath(work), relative) or not os.path.isfile(path):
        return "that is not a plain file in the copy"
    if not is_test(relative) or command_for(top, relative, "python3") is None:
        return "the name is not a test file of a supported framework (see attack_round.json)"
    if os.path.lexists(os.path.join(top, relative)):
        return "the project has that file already; an attack test is a new file, no test is edited"
    if os.path.getsize(path) > LIMITS["test_bytes"]:
        return f"over {LIMITS['test_bytes']} bytes; one hole, one small test"
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    for needed in (RAN, GOT_IN, HONEST, "ATTACK_MARK"):
        if needed not in text:
            return f"the test does not hold {needed}"
    for item in DATA["refused"]:
        hit = re.search(item["pattern"], text)
        if hit:
            return f"refused content, {item['why']}: {hit.group(0)[:60]!r}"
    return ""


def digest(path):
    """Return a file's SHA-256."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def tree_of(top):
    """Return {path: digest} of the project's files."""
    return {name: digest(os.path.join(top, name)) for name in attack_box.listed(top)
            if not attack_box.left_out(name) and os.path.isfile(os.path.join(top, name))}


def changed(top, before, only=lambda name: True):
    """Return the paths, of those only picks, that are no longer as before holds them, new files included."""
    after = tree_of(top)
    return sorted(name for name in set(before) | set(after) if only(name) and before.get(name) != after.get(name))


def hollow_out(copy):
    """Remove the copy's source files that are not tests."""
    sources = {item["suffix"] for item in DATA["frameworks"]}
    for root, folders, names in os.walk(copy):
        folders[:] = [name for name in folders if name not in LIMITS["dependency_folders"]]
        for name in names:
            path = os.path.join(root, name)
            relative = os.path.relpath(path, copy).replace(os.sep, "/")
            if os.path.splitext(name)[1] in sources and not is_test(relative):
                os.remove(path)


def run_once(top, test, relative, python, hollow=False):
    """Run the test on a fresh copy of the project, with its source removed when hollow.

    Return (attack ran, got in, honest passed, exit code, output).
    """
    scratch = attack_box.new_scratch()
    try:
        copy = os.path.join(scratch, "copy")
        attack_box.copy_project(top, copy)
        if hollow:
            hollow_out(copy)
        target = os.path.join(copy, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.lexists(target):
            os.remove(target)
        shutil.copyfile(test, target)
        mark = secrets.token_hex(8)
        code, output = attack_box.run(command_for(top, relative, python), scratch, mark)
    finally:
        attack_box.drop(scratch)
    ran, got_in, honest = (re.search(f"{word}: *{mark}", output) is not None for word in (RAN, GOT_IN, HONEST))
    return ran, got_in, honest, code, output


def verdict(top, test, relative, python):
    """Return ("proven" | "held" | "unclear", output): proven and held each need two runs that agree.

    A third run has the project's source removed: a test whose honest case still passes then never used it.
    """
    if run_once(top, test, relative, python, hollow=True)[2]:
        return "unclear", "the honest case passes with the project's source removed: the test does not use its code"
    seen = set()
    for _ in range(2):
        ran, got_in, honest, code, output = run_once(top, test, relative, python)
        if ran and got_in and honest and code != 0:
            seen.add("proven")
        elif ran and not got_in and honest and code == 0:
            seen.add("held")
        else:
            return "unclear", output
    return (seen.pop() if len(seen) == 1 else "unclear"), output
