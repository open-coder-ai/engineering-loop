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
