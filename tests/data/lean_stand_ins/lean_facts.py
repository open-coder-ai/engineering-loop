"""Stand-in for the facts: a file holding BUG blocks, `not done` in shown.md blocks, the signals are the Touches."""
import hashlib
import os
import subprocess
import time

import lean_record


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def _bytes(repo, name):
    with open(os.path.join(repo, name), "rb") as handle:
        return handle.read()


def _setting(name):
    """Return the number a test put in the loop's home, else 0."""
    path = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], name)
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        return float(handle.read())


def take(ctx, said=None):
    """Return the facts of the tree as it stands."""
    with open(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "taken"), "a", encoding="utf-8") as handle:
        handle.write("x")
    if said:
        said("the named tests ran")
    time.sleep(_setting("facts-sleep"))
    if _setting("facts-die"):
        raise SystemExit("the stand-in ended without a result")
    names = sorted(_git(ctx.repo, "ls-files", "-co", "--exclude-standard").splitlines())
    seen, bugs = hashlib.sha256(), []
    for name in names:
        data = _bytes(ctx.repo, name)
        seen.update(name.encode() + b"\0" + data)
        if b"BUG" in data:
            bugs.append(name)
    with open(os.path.join(ctx.run, "shown.md"), encoding="utf-8") as handle:
        undone = [line.split(":")[0] for line in handle if ": not done:" in line]
    held = lean_record.get(ctx.spec, "points")
    broken = [name for name in bugs if b"BROKEN" in _bytes(ctx.repo, name)]
    return {"tree": seen.hexdigest(), "base": ctx.base, "secrets": [], "old_tests": {"broken": broken},
            "bugs": bugs, "undone": undone, "signals": held["touches"]}


def blocking(facts, tries_left=True):
    """Return why the run may not go on; with no tries left only what no pull request may carry."""
    lost = [f"an old test is broken: {name}" for name in facts["old_tests"]["broken"]]
    if not tries_left:
        return lost
    return (lost + [f"the tests fail: {name} holds a bug" for name in facts["bugs"]]
            + [f"{name} is not done" for name in facts["undone"]])
