"""The verify box's two guards before it runs a command: no credential in its environment, no oversized checkout.

Names and patterns of credential-bearing variables are in verify_box.json ("env_names", "env_patterns", and the words
of "secret_words"). A --checkout that is / , the home folder or a folder holding it, the system temp root, or a strict
ancestor of the git worktree top holding the current folder is refused before anything runs.
"""
import fnmatch
import os
import subprocess
import tempfile

import loop_paths


def credential_names(environ, policy):
    """Return the names in environ that the policy lists: exact, by pattern, or with a secret word as a whole part
    (split on _ and -, any case: MY_TOKEN goes, TOKENIZERS_PARALLELISM and SECRETARY_NAME stay)."""
    names = {name.upper() for name in policy.get("env_names", [])}
    patterns = [pattern.upper() for pattern in policy.get("env_patterns", [])]
    words = {word.upper() for word in policy.get("secret_words", [])}
    found = []
    for name in environ:
        upper = name.upper()
        if upper in names or any(fnmatch.fnmatchcase(upper, pattern) for pattern in patterns) \
                or not words.isdisjoint(upper.replace("-", "_").split("_")):
            found.append(name)
    return found


def scrub(environ, policy, keep=()):
    """Remove the credential-bearing names from environ (os.environ or a dict) in place, but those in `keep`; return
    how many."""
    wanted = {name.upper() for name in keep}
    found = [name for name in credential_names(environ, policy) if name.upper() not in wanted]
    for name in found:
        del environ[name]
    return len(found)


def status(count):
    """Return the clause the box's one line gets: how many names were removed (the count, never a name or a value)."""
    return f"environment: {count} credential-bearing name{'' if count == 1 else 's'} removed"


def worktree_top(folder):
    """Return the resolved top of the git worktree that holds folder, or "" (no git, or not in a worktree)."""
    try:
        done = loop_paths.run_in(folder, ["rev-parse", "--show-toplevel"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return ""
    return os.path.realpath(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else ""


def _holds(folder, path):
    """Say whether folder is path or holds it (both resolved)."""
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # another drive
        return False


def checkout_refusal(checkout, home=None, cwd=None):
    """Return why this --checkout is far wider than a checkout (a line for the person), or "" when it is fine."""
    real = os.path.realpath(checkout)
    home = os.path.realpath(os.path.expanduser("~")) if home is None else home
    if real == os.path.realpath(os.sep):
        return "--checkout is the root folder, which is not a checkout"
    temp = {os.path.realpath(tempfile.gettempdir()), os.path.realpath("/tmp")}
    if real in temp:
        return f"--checkout {real} is the system temp folder itself, which is not a checkout"
    if _holds(real, home):
        return f"--checkout {real} is the home folder or holds it, which is not a checkout"
    top = worktree_top(os.getcwd() if cwd is None else cwd)
    if top and real != top and _holds(real, top):
        return f"--checkout {real} is above the git worktree {top} that holds the current folder; name the worktree"
    return ""
