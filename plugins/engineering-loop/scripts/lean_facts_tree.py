"""The working tree as a git tree id, clean copies of it, and which of its files are the tests' own."""
import json
import os
import re
import tempfile

import loop_paths
import suite_clone
import verify_checkout
import lean_facts_origin as origin
import lean_modules
from check_sizing import is_test
from gate_base import git, names, secret_paths
from lean_named import somebody_named
from loop_md import is_build_output, read_text, stop, tracked_at, untracked, write_atomic

AT_OPEN = "untracked-at-open"  # in the run folder: the untracked files there when the run opened, NUL-separated
CHANGED_AT_OPEN = "changed-at-open"  # in the run folder: {name: HEAD's object} of the tracked files changed by then
RUNNER = re.compile(r"^(\.?pytest\.ini|jest\.config\..*|vitest\.(config|workspace)\..*|\.mocharc.*|karma\.conf\..*)$")
SIDE_FOLDERS = {"__snapshots__", "testdata", "__fixtures__", "fixtures"}
SECTIONS = {"pyproject.toml": re.compile(r"^\[\[?\s*tool\.pytest\b"), "setup.cfg": re.compile(r"^\[tool:pytest\]"),
            "tox.ini": re.compile(r"^\[pytest\]")}
COLLECTED = set()  # of one take: test files whose names do not say so, as the test command ran them
PACKAGE_KEYS = ("jest", "vitest", "mocha")
SCRIPT_KEYS = ("test", "pretest", "posttest")


def written(repo, env, *args):
    """Run git in the repository with these variables more; return its output, or stop."""
    done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             check=False, timeout=600, env={**suite_clone.git_environment(args), **env})
    if done.returncode:
        stop(f"git {args[0]}: {done.stderr.strip()[:300]}")
    return done.stdout


def note_untracked(run, repo):
    """Keep, once, the names of all untracked files there when the run opens; the run folder is never committed."""
    held = os.path.join(run, AT_OPEN)
    if not os.path.exists(held):
        os.makedirs(run, exist_ok=True)
        write_atomic(held, "\0".join(untracked(repo, build_output=True)))


def there_at_open(run):
    """Return the names note_untracked kept; none when nothing was kept."""
    held = os.path.join(run, AT_OPEN) if run else ""
    return set(read_text(held).split("\0")) if held and os.path.exists(held) else set()


def changed_before(repo, run):
    """Return the tracked files that were changed and not committed at the open and whose HEAD is still that one."""
    path = os.path.join(run, CHANGED_AT_OPEN) if run else ""
    held = json.loads(read_text(path)) if path and os.path.isfile(path) else {}
    return unmoved(repo, held)


def head_blobs(repo):
    """Return {path: object} of everything HEAD holds, from one git process, wherever in the repository it runs."""
    out = git(repo, "ls-tree", "-r", "-z", "--full-tree", "HEAD")
    return {entry.split("\t", 1)[1]: entry.split("\t", 1)[0] for entry in out.split("\0") if entry}


def unmoved(repo, held):
    """Return the names of {name: HEAD's object then} for which HEAD still holds that object."""
    now = head_blobs(repo) if held else {}
    return {name for name, blob in held.items() if now.get(name, "") == blob}


def differing(repo):
    """Return the files that differ from HEAD (work tree or index) and the untracked ones, build output left out."""
    found = set(names(git(repo, "diff", "--name-only", "--no-renames", "--ignore-submodules=dirty", "-z", "HEAD")))
    tracked = tracked_at(repo)
    return found | {name for name in untracked(repo, build_output=True) if not is_build_output(name, tracked=tracked)}


def taken(repo, run):
    """Return (the files that are the change's, those left as they are): the change is what somebody named. What was
    there before the run is the person's unless the points name it; a secret-named one there before never counts."""
    said, built = somebody_named(run)
    opened = there_at_open(run)
    theirs = opened | changed_before(repo, run)
    import lean_kept  # here: it imports this module
    said = lean_kept.counted(run, said, theirs)
    new = untracked(repo, build_output=True)
    secret = set(secret_paths([*new, *sorted(theirs)]))  # staged or not
    found = (differing(repo) | {name for name in new if name in said | built}) - secret  # named: no build output
    mine = {name for name in found if name in said or name in built and name not in theirs}
    return mine, sorted(found - mine)


def only_built(repo, run):
    """Return the untracked files left out of the change as build output, those there at open not among them."""
    return sorted(set(untracked(repo, build_output=True)) - differing(repo) - there_at_open(run) - taken(repo, run)[0])


def left_out(repo, run):
    """Return the secret-named files left out of the change that were not there at open, to be said."""
    before = there_at_open(run)
    return sorted(name for name in secret_paths(untracked(repo)) if name not in before)


def tree_id(repo, run=""):
    """Return the tree id of the change: HEAD, with the files that are the change's as they are on disk. The
    person's index is not read, so what they had staged is no part of it."""
    with tempfile.TemporaryDirectory(prefix="lean-index-") as folder:
        env = {"GIT_INDEX_FILE": os.path.join(folder, "index")}
        written(repo, env, "read-tree", "HEAD")
        held = head_blobs(repo)
        mine = sorted(name for name in taken(repo, run)[0]
                      if os.path.lexists(os.path.join(repo, name)) or name in held)
        for start in range(0, len(mine), 100):
            written(repo, env, "add", "-A", "--", *(f":(top,literal){name}" for name in mine[start:start + 100]))
        return written(repo, env, "write-tree").strip()


def present_base(repo, recorded, default):
    """Return the run's base now: where HEAD left origin's default branch when the recorded base lies before that,
    else the recorded one. So only what origin's default branch already holds ever leaves the run's change."""
    ref = f"refs/remotes/origin/{default}"
    if not git(repo, "rev-parse", "--verify", "--quiet", ref, check=False):
        return recorded
    merged = (git(repo, "merge-base", "HEAD", ref, check=False) or "").strip()
    before = merged and (git(repo, "merge-base", recorded, merged, check=False) or "").strip() == recorded
    return merged if before else recorded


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


def copy(repo, commit, folder, also=""):
    """Return a fresh clone of the commit under a new folder, cut off from the repository, dependencies linked."""
    place = tempfile.mkdtemp(prefix="copy-", dir=folder)
    try:
        tree = suite_clone.checkout(repo, place, commit)
        links = verify_checkout.refuse_outside_the_commit(tree, commit, modules=True)
        verify_checkout.refuse_escaping_links(tree, links)
        if also and suite_clone.git(tree, "cat-file", "-e", f"{also}^{{commit}}")[0] != 0:
            suite_clone.git(tree, "fetch", "--quiet", "--update-shallow", repo, also)  # a shallow source: not copied
        suite_clone.cut(tree)
    except suite_clone.Failed as error:
        stop(f"cannot make a clean copy: {error}")
    origin.link_dependencies(repo, tree)
    origin.copy_settings(repo, tree)
    origin.redirect(repo, tree)
    lean_modules.fill_copy(repo, tree)
    return tree


def is_side(path):
    """Say whether a file belongs to the tests: a test, a conftest, a snapshot or test data."""
    parts = path.split("/")
    return (is_test(path) or path in COLLECTED or parts[-1] == "conftest.py" or parts[-1].endswith((".snap", ".ambr"))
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
