"""The working tree as a git tree id, clean copies of it, and which of its files are the tests' own."""
import json
import os
import re
import shutil
import tempfile

import loop_paths
import suite_clone
import verify_checkout
import lean_facts_origin as origin
from check_sizing import is_test
from gate_base import git, names
from loop_md import is_build_output, read_text, stop, tracked_at, untracked

AT_OPEN = "untracked-at-open"  # in the run folder: the untracked files there when the run opened, NUL-separated
RUNNER = re.compile(r"^(\.?pytest\.ini|jest\.config\..*|vitest\.(config|workspace)\..*|\.mocharc.*|karma\.conf\..*)$")
SIDE_FOLDERS = {"__snapshots__", "testdata", "__fixtures__", "fixtures"}
SECTIONS = {"pyproject.toml": re.compile(r"^\[\[?\s*tool\.pytest\b"), "setup.cfg": re.compile(r"^\[tool:pytest\]"),
            "tox.ini": re.compile(r"^\[pytest\]")}
PACKAGE_KEYS = ("jest", "vitest", "mocha")
SCRIPT_KEYS = ("test", "pretest", "posttest")


def written(repo, env, *args):
    """Run git in the repository with these variables more; return its output, or stop."""
    done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             check=False, timeout=600, env={**suite_clone.git_environment(args), **env})
    if done.returncode:
        stop(f"git {args[0]}: {done.stderr.strip()[:300]}")
    return done.stdout


def left_alone(repo, run):
    """Return the untracked files that are not the run's: build output and what was there when it opened."""
    held = os.path.join(run, AT_OPEN) if run else ""
    before = set(read_text(held).split("\0")) if held and os.path.exists(held) else set()
    tracked = tracked_at(repo)
    return {name for name in untracked(repo, build_output=True)
            if name in before or is_build_output(name, tracked=tracked)}


def tree_id(repo, run=""):
    """Return the tree id of the working tree: tracked files as they are, and the run's new files."""
    with tempfile.TemporaryDirectory(prefix="lean-index-") as folder:
        env = {"GIT_INDEX_FILE": os.path.join(folder, "index")}
        real = loop_paths.git_dirs(repo, contained=False)[0]  # the person's checkout may be a linked worktree
        if os.path.isfile(os.path.join(real, "index")):
            shutil.copy2(os.path.join(real, "index"), env["GIT_INDEX_FILE"])
        written(repo, env, "add", "-u", "--", ":/")
        skip = left_alone(repo, run)
        new = [name for name in untracked(repo, build_output=True) if name not in skip]
        for start in range(0, len(new), 100):
            written(repo, env, "add", "--", *(f":(top,literal){name}" for name in new[start:start + 100]))
        return written(repo, env, "write-tree").strip()


def commit_of(repo, tree, base):
    """Return a commit of the tree on the base, on no branch."""
    who = {f"GIT_{kind}_{what}": value for kind in ("AUTHOR", "COMMITTER")
           for what, value in (("NAME", "lean facts"), ("EMAIL", "lean@localhost"))}
    message = loop_paths.subject("notes", project="lean", feature="facts", what="tree")
    return written(repo, who, "commit-tree", tree, "-p", base, "-m", message).strip()


def changes(repo, base, commit):
    """Return {path: A, M or D} of base to commit; a rename is one of each."""
    out = names(git(repo, "diff", "--name-status", "--no-renames", "--ignore-submodules=dirty", "-z", base, commit))
    return {path: kind[0] for kind, path in zip(out[::2], out[1::2])}


def copy(repo, commit, folder):
    """Return a fresh clone of the commit under a new folder, cut off from the repository, dependencies linked."""
    place = tempfile.mkdtemp(prefix="copy-", dir=folder)
    try:
        tree = suite_clone.checkout(repo, place, commit)
        links = verify_checkout.refuse_outside_the_commit(tree, commit)
        verify_checkout.refuse_escaping_links(tree, links)
        suite_clone.cut(tree)
    except suite_clone.Failed as error:
        stop(f"cannot make a clean copy: {error}")
    origin.link_dependencies(repo, tree)
    origin.redirect(repo, tree)
    return tree


def is_side(path):
    """Say whether a file belongs to the tests: a test, a conftest, a snapshot or test data."""
    parts = path.split("/")
    return (is_test(path) or parts[-1] == "conftest.py" or parts[-1].endswith((".snap", ".ambr"))
            or bool(SIDE_FOLDERS & set(parts[:-1])))


def is_runner_file(path, commands):
    """Say whether a whole file is a test runner's settings."""
    name = path.rsplit("/", 1)[-1]
    return bool(RUNNER.match(name)) or name in ("Makefile", "makefile") and any(
        command.split()[:1] == ["make"] for command in commands)


def bytes_at(tree, commit, path):
    """Return a file's bytes at a commit of the copy, or None."""
    done = loop_paths.run_in(tree, ["cat-file", "blob", f"{commit}:{path}"], capture_output=True, check=False,
                             timeout=120, env=suite_clone.git_environment(("cat-file",)))
    return done.stdout if done.returncode == 0 else None


def put(tree, commit, path):
    """Make a file of the copy what it is at the commit; remove it when the commit has none."""
    target, data = os.path.join(tree, path), bytes_at(tree, commit, path)
    if os.path.islink(target) or data is None and os.path.isfile(target):
        os.remove(target)
    if data is not None:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(data)


def blocks(text, wanted):
    """Split an ini or toml text into (the other lines, the sections whose header matches)."""
    other, found, inside = [], [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("["):
            inside = bool(wanted.match(line))
        (found if inside else other).append(line)
    return "".join(other), "".join(found)


def merged_settings(name, old, new):
    """Return the new file with the runner's settings as they were, or None when those did not change."""
    if name in SECTIONS:
        was, now = blocks(old, SECTIONS[name])[1], blocks(new, SECTIONS[name])
        return None if was.strip() == now[1].strip() else now[0].rstrip("\n") + "\n" + was
    try:
        was, now = json.loads(old or "{}"), json.loads(new)
        scripts = dict(now.get("scripts") or {})
        for key in SCRIPT_KEYS:
            scripts.pop(key, None)
            if key in (was.get("scripts") or {}):
                scripts[key] = was["scripts"][key]
        kept = {**{key: value for key, value in now.items() if key not in PACKAGE_KEYS},
                **{key: was[key] for key in PACKAGE_KEYS if key in was}, "scripts": scripts}
    except (ValueError, AttributeError, TypeError):
        return None
    if not kept["scripts"] and "scripts" not in now:
        del kept["scripts"]
    return None if kept == now else json.dumps(kept, indent=2)


def old_tests_copy(tree, base, changed, commands):
    """Put the tests and the runner's settings of the copy back to the base; return the runner files altered."""
    settings = []
    for path, kind in changed.items():
        name = path.rsplit("/", 1)[-1]
        if is_side(path) or is_runner_file(path, commands):
            put(tree, base, path)
            if is_runner_file(path, commands):
                settings.append(path)
        elif name in SECTIONS and kind == "D":
            put(tree, base, path)
        elif (name in SECTIONS or name == "package.json") and kind != "D":
            old = (bytes_at(tree, base, path) or b"").decode("utf-8", "replace")
            text = merged_settings(name, old, read_text(os.path.join(tree, path)))
            if text is not None:
                with open(os.path.join(tree, path), "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                settings.append(path)
    return settings
