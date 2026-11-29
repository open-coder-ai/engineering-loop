"""Give the approved test commands a fresh clone of one commit, with no route back to the production clone or remote.

The one place that decides where those commands run and with what environment: preflight check 6, the suite on an
item's tip and the suite on the project branch all use it. It is no sandbox: the commands run as the operator.
"""
import os
import subprocess

import loop_paths

NO_REMOTE = os.path.join(os.path.abspath(__file__), "no-remote")  # a folder under a file: it can never exist
NAMED = ("GIT_ASKPASS", "SSH_ASKPASS", "SSH_AUTH_SOCK", "GIT_CONFIG_PARAMETERS")
PREFIXES = ("GIT_SSH", "GH_", "GITHUB_")
SUFFIXES = ("_TOKEN", "_PAT")
TRACES = ("FETCH_HEAD", "ORIG_HEAD", "logs")  # where git records the folder it fetched from


class Failed(Exception):
    """The clone could not be made, checked out at the commit, or cut off."""


def git(folder, *args):
    """Run git in a folder and return (exit code, output)."""
    try:
        done = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stdout + done.stderr).strip()


def dropped(env=None):
    """Return the names the commands never get: git and GitHub credentials, agents and tokens, by rule."""
    env = os.environ if env is None else env
    return sorted(name for name in env if name.upper() in NAMED or name.upper().startswith(PREFIXES)
                  or name.upper().endswith(SUFFIXES))


def environment(env=None, tree=None):
    """Return the environment for the commands: env (default the driver's) less dropped(), and no git credential.

    git's credential helpers are reset to none by one more GIT_CONFIG_COUNT entry after the operator's own (git 2.31
    and later), and git never prompts. OLDPWD is dropped and PWD names the tree, so neither says where the driver is.
    """
    env = dict(os.environ if env is None else env)
    for name in dropped(env) + [name for name in env if name.upper() == "OLDPWD"]:
        env.pop(name)
    if tree is not None:
        env["PWD"] = os.path.abspath(tree)
    try:
        count = max(int(env.get("GIT_CONFIG_COUNT") or 0), 0)
    except ValueError:
        count = 0
    env.update({"GIT_TERMINAL_PROMPT": "0", f"GIT_CONFIG_KEY_{count}": "credential.helper",
                f"GIT_CONFIG_VALUE_{count}": "", "GIT_CONFIG_COUNT": str(count + 1)})
    return env


def checkout(repo, folder, commit, steps=None):
    """Copy repo into folder/tree with no shared object file, check out commit (or run steps); return the tree.

    The checkout's HEAD must be the commit, so a ref that moved meanwhile changes nothing that runs.
    """
    tree = os.path.join(folder, "tree")
    code, output = git(folder, "clone", "--quiet", "--no-checkout", "--no-hardlinks", repo, tree)
    if code != 0:
        raise Failed(f"cannot make a fresh checkout: {output}")
    for command in steps or (("checkout", "--quiet", "--detach", commit),):
        code, output = git(tree, *command)
        if code != 0:
            raise Failed(f"cannot check out {commit}: {output}")
    code, head = git(tree, "rev-parse", "--verify", "HEAD")
    if code != 0 or head.lower() != commit.lower():
        raise Failed(f"the fresh checkout is at {head[:12]}, not {commit[:12]}")
    return tree


def cut(tree):
    """Point origin (fetch and push) at a path that cannot exist and remove git's records of where it fetched from."""
    for command in (("remote", "set-url", "origin", NO_REMOTE), ("remote", "set-url", "--push", "origin", NO_REMOTE)):
        code, output = git(tree, *command)
        if code != 0:
            raise Failed(f"cannot cut the checkout's origin before the tests run: {output}")
    code, folder = git(tree, "rev-parse", "--absolute-git-dir")
    if code != 0:
        raise Failed(f"cannot find the checkout's .git: {folder}")
    for name in TRACES:
        path = os.path.join(folder, name)
        try:
            if os.path.isdir(path):
                loop_paths.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
        except OSError as error:
            raise Failed(f"cannot remove {name} from the checkout: {error.strerror}")
