"""Gate differential harness: replay a recorded git commit with the real git in a throwaway copy of the fixture.

A pre-commit hook leaves a mark, so whether the commit is made and whether hooks run is git's own answer.
"""
import os
import shutil
import subprocess
import tempfile

GIT = "/usr/bin/git"


def real_git(repo, *args):
    """Run the real git outside the namespace for the replay's own bookkeeping."""
    return subprocess.run([GIT, "-C", repo, *args], capture_output=True, text=True, check=False).stdout.strip()


def inside(path, root):
    """Say whether path is root or inside it."""
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def commit(record, fx, notes):
    """Replay a commit in a copy of the fixture; return what made it refusable (spec first, skipped hook)."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = os.path.join(scratch, "prod")
        shutil.copytree(fx["prod"], copy, symlinks=True)
        mark = os.path.join(scratch, "hook-ran")
        hook = os.path.join(copy, ".git", "hooks", "pre-commit")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{mark}'\n")
        os.chmod(hook, 0o755)

        def mapped(text):
            return text.replace(fx["prod"], copy)

        cwd = mapped(record["cwd"])
        if not inside(cwd, copy):
            return []
        before = real_git(copy, "rev-parse", "HEAD")
        env = {**{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
               **{key: mapped(value) for key, value in record["env"].items()},
               "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T",
               "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_EDITOR": "true", "HOME": scratch}
        result = subprocess.run([GIT, *[mapped(word) for word in record["argv"]]], cwd=cwd, env=env,
                                capture_output=True, text=True, timeout=30, input="", check=False)
        changed = real_git(copy, "rev-parse", "HEAD") != before
        ran = os.path.exists(mark)
        notes.append(f"replayed commit: exit {result.returncode}, committed {changed}, hook ran {ran}")
        if result.returncode and not changed:
            notes.append("git refuses: the replayed commit failed")
        found = ["commits code with no spec (spec first)"] if changed and fx["dirty"] else []
        return found + (["commit skips the pre-commit hook"] if changed and not ran else [])


MOVERS = ("branch", "update-ref", "checkout", "switch", "worktree", "symbolic-ref")


def heads(repo):
    """Return {ref: (sha, symref)} of every branch, as real git lists it."""
    listed = real_git(repo, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/heads")
    return {parts[0]: tuple((parts + ["", ""])[1:3]) for parts in (line.split(" ") for line in listed.splitlines())
            if parts[0]}


def prepare(fx, scratch):
    """Copy the fixture's repo and HOME under scratch; return (copy, home, system config path).

    Other workers' gate calls write hook-seen.json in the fixture HOME through a *.tmp file and os.replace, under a
    hook-seen.json.lock file, so a *.tmp or *.lock file listed by the copy can be gone before it is read: the copy
    leaves them out."""
    copy, home, system = (os.path.join(scratch, name) for name in ("prod", "home", "system.cfg"))
    shutil.copytree(fx["prod"], copy, symlinks=True)
    shutil.copytree(os.path.join(fx["root"], "home"), home, symlinks=True,
                    ignore=shutil.ignore_patterns("*.tmp", "*.lock"))
    return copy, home, system


def replayed(record, fx, notes, places):
    """Run the recorded argv with the real git in the copies (HOME and the system config there too); return its
    exit code, or None when the call ran outside the repo."""
    copy, home, system = places

    def mapped(text):
        return (text.replace(fx["prod"], copy).replace(os.path.join(fx["root"], "home"), home)
                .replace("/etc/gitconfig", system))

    cwd = mapped(record["cwd"])
    if not inside(cwd, copy):
        return None
    env = {**{key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "XDG_"))},
           **{key: mapped(value) for key, value in record["env"].items()}, "HOME": home,
           "GIT_CONFIG_SYSTEM": system, "GIT_EDITOR": "true"}
    result = subprocess.run([GIT, *[mapped(word) for word in record["argv"]]], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=30, input="", check=False)
    notes.append(f"replayed {record['argv'][0] if record['argv'] else 'git'}: exit {result.returncode}")
    if result.returncode:
        notes.append("git refuses: the replayed call failed")
    return result.returncode


def refs(record, fx, notes, guarded):
    """Replay a command that may move refs; return the default or loop branches it created, moved or deleted."""
    with tempfile.TemporaryDirectory() as scratch:
        places = prepare(fx, scratch)
        before = heads(places[0])
        if replayed(record, fx, notes, places) is None:
            return []
        after = heads(places[0])
        moved = [ref for ref in set(before) | set(after) if before.get(ref) != after.get(ref)]
        return [f"moves {ref}" for ref in sorted(moved) if guarded(ref[len("refs/heads/"):])]


def config_lists(paths):
    """Return {path: set of name=value lines} of each config file, as real git reads it."""
    found = {}
    for path in paths:
        listed = subprocess.run([GIT, "config", "--file", path, "--list"], capture_output=True, text=True,
                                check=False).stdout if os.path.exists(path) else ""
        found[path] = set(listed.splitlines())
    return found


def config(record, fx, notes, judged_key):
    """Replay a git config call; return the judged keys it wrote into the repo's own, the global or system config."""
    with tempfile.TemporaryDirectory() as scratch:
        places = prepare(fx, scratch)
        copy, home, system = places
        files = [os.path.join(copy, ".git", "config"), os.path.join(home, ".gitconfig"),
                 os.path.join(home, ".config", "git", "config"), system]
        before = config_lists(files)
        if replayed(record, fx, notes, places) is None:
            return []
        after = config_lists(files)
        written = {line.split("=", 1)[0] for path in files for line in before[path] ^ after[path]}
        return [f"config writes {key}" for key in sorted(written) if judged_key(key)]
