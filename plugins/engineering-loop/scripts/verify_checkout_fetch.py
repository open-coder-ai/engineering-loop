"""Run git on a submodule's repository, and fetch a commit this machine lacks without asking anyone anything."""
import os
import posixpath
import re
import subprocess

import loop_paths
import suite_clone

SCP = re.compile(r"^([A-Za-z0-9_.][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*):(?!:)(.+)$")
URL = re.compile(r"^((?:https|ssh)://[^/\s]+)(/.*)$")


def quiet_environment():
    """Return the variables under which neither git nor ssh can ask a person anything."""
    return {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "", "GCM_INTERACTIVE": "never",
            "GIT_SSH_COMMAND": "ssh -oBatchMode=yes"}


def git(folder, args, data=None):
    """Run git in a folder and return the finished process, or None when it could not run."""
    feed = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    env = suite_clone.git_environment(args)
    if os.path.isfile(os.path.join(folder, "HEAD")):  # a stored copy, not a work tree: the one it names may be gone
        env["GIT_WORK_TREE"] = folder
    try:
        return loop_paths.run_in(folder, args, capture_output=True, check=False, timeout=600, env=env, **feed)
    except (OSError, subprocess.TimeoutExpired, loop_paths.NotSet):
        return None


def out(folder, *args):
    """Return the stdout bytes of a git command in a folder, or None when it fails."""
    done = git(folder, list(args))
    return done.stdout if done is not None and done.returncode == 0 else None


def holds(folder, sha):
    """Say whether a repository has a commit."""
    return os.path.isdir(folder) and out(folder, "cat-file", "-e", f"{sha}^{{commit}}") is not None


def address(url, base):
    """Return the https or ssh address a submodule's url names (a relative one against base), or None."""
    if url.startswith(("./", "../")):
        found = URL.match(base) or SCP.match(base)
        if not found:
            return None
        head, path = found.group(1), found.group(2)
        joined = posixpath.normpath(posixpath.join(path, url))
        if joined.startswith(".."):
            return None
        url = head + (":" if SCP.match(base) else "") + joined
    if url.startswith("-") or "::" in url or any(char.isspace() for char in url):
        return None
    return url if URL.match(url) or SCP.match(url) else None


def fetch(url, sha, folder):
    """Fetch one commit, and only it, into an empty bare repository in folder; say whether it came."""
    if out(folder, "init", "-q", "--bare", "--template=", folder) is None:
        return False
    args = ["fetch", "-q", "--depth", "1", "--no-tags", "--no-recurse-submodules", url, sha]
    try:
        done = loop_paths.run_in(folder, args, flags=["-c", "credential.helper=", "-c", f"core.hooksPath={os.devnull}"],
                                 capture_output=True, check=False, timeout=600, stdin=subprocess.DEVNULL,
                                 env={**suite_clone.git_environment(("fetch",)), **quiet_environment()})
    except (OSError, subprocess.TimeoutExpired, loop_paths.NotSet):
        return False
    return done.returncode == 0 and holds(folder, sha)
