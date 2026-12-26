"""Give the approved test commands a fresh clone of one commit, with no route back to the production clone or remote.

The one place that decides where those commands run and with what environment: preflight check 6, the suite on an
item's tip and the suite on the project branch all use it. It is no sandbox: the commands run as the operator.
"""
import os
import re
import shutil
import subprocess
import sys

import loop_git
import loop_paths

NO_REMOTE = os.path.join(os.path.abspath(__file__), "no-remote")  # a folder under a file: it can never exist
NAMED = ("GIT_ASKPASS", "SSH_ASKPASS", "SSH_AUTH_SOCK", "GIT_CONFIG_PARAMETERS", "GIT_PROXY_COMMAND", "GIT_EXEC_PATH")
PREFIXES = ("GIT_SSH", "GH_", "GITHUB_")
SUFFIXES = ("_TOKEN", "_PAT")
KEY_ENDS = ("_KEY", "_SECRET", "_TOKEN", "_PASSWORD", "_CREDENTIALS")  # a key by its name, whatever it begins with
KEY_NAMES = ("AWS_ACCESS_KEY_ID",)  # says whose key, so it goes with it
KEPT = "Tests keep"  # the settings line that names the keys the tests need
TRACES = ("FETCH_HEAD", "ORIG_HEAD", "logs")  # where git records the folder it fetched from
# What chooses a repository, worktree, object store or config file: git's own `git rev-parse --local-env-vars` (2.43),
# less GIT_CONFIG_COUNT (the operator's entries are kept), plus the discovery and config-file variables of git(1).
LOCATIONS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
             "GIT_REPLACE_REF_BASE", "GIT_NO_REPLACE_OBJECTS", "GIT_PREFIX", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
             "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM",
             "GIT_CONFIG_NOSYSTEM")
PLAIN_WORD = re.compile(r"[A-Za-z0-9_./:,+@=-]+")  # a word that means the same to bash and as a program argument


class Failed(Exception):
    """The clone could not be made, checked out at the commit, or cut off."""


def git_environment(args=()):
    """Return the environment every git call of preparation and cut runs with: the driver's, less every GIT_* name.

    An inherited GIT_DIR, GIT_WORK_TREE or GIT_INDEX_FILE would otherwise point git at another repository. Lazy fetch
    and, but for the verb args[0] when it reaches a remote on purpose (clone, fetch), transports are off (loop_git).
    """
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    return loop_git.stripped_env(args, env)


def git(folder, *args):
    """Run git in a folder with git_environment() and return (exit code, output)."""
    try:
        done = loop_paths.run_in(folder, args, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", check=False, timeout=600, env=git_environment(args))
    except (OSError, subprocess.TimeoutExpired, loop_paths.NotSet) as error:
        return 1, str(error)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stdout + done.stderr).strip()


def keepable(name):
    """Say whether the settings line may give a name to the tests: never git's, GitHub's or a token's by name."""
    upper = name.upper()
    return not (upper in NAMED or upper.startswith(PREFIXES) or upper.endswith(SUFFIXES))


def kept(settings):
    """Return the names on the settings file's `Tests keep` line."""
    if not settings or not os.path.isfile(settings):
        return ()
    with open(settings, encoding="utf-8", errors="replace") as handle:
        found = re.search(rf"(?m)^-[ \t]*{KEPT}:(.*)$", handle.read())
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", found.group(1).split("<!--")[0]) if found else []
    return tuple(word for word in words if word.lower() != "none")


def settings_of(repo):
    """Return the settings file of a repository, or "" where the loop knows none."""
    try:
        return loop_paths.locate(repo)["settings"] if repo else ""
    except (loop_paths.NotSet, OSError, ValueError):
        return ""


def keys(env):
    """Return the keys by how their names end, never a setting; the verify box has its own wider list."""
    return sorted(name for name in env
                  if keepable(name) and (name.upper().endswith(KEY_ENDS) or name.upper() in KEY_NAMES))


def dropped(env=None, keep=()):
    """Return the names the commands never get: git's and GitHub's credentials, agents and tokens by rule, and the
    keys but for those in `keep`."""
    env = os.environ if env is None else env
    wanted = {name.upper() for name in keep}
    return sorted([name for name in env if not keepable(name)]
                  + [name for name in keys(env) if name.upper() not in wanted])


def said(settings, keep=(), env=None):
    """Return the lines on the keys, names only: those the tests do not get, with the settings line that gives one, and
    those the line gives."""
    names = keys(os.environ if env is None else env)
    wanted = {name.upper() for name in keep}
    given = [name for name in names if name.upper() in wanted]
    held = [name for name in names if name not in given]
    lines = [f"The tests do not get these keys of your environment: {', '.join(held)}. If a test needs one, add "
             f"`- {KEPT}: NAME` to {settings}."] if held else []
    return lines + ([f"The tests get {', '.join(given)}, as the `{KEPT}` line of {settings} says."] if given else [])


def for_run(ctx, tree):
    """Return a project run's suite environment; keep the named keys in ctx for the box, say once what was taken."""
    settings = settings_of(ctx.get("production"))
    ctx["keep"] = kept(settings)
    lines = said(settings or "engineering-loop.md", ctx["keep"])
    if lines and ctx.get("keys_said") != lines:
        ctx["keys_said"] = lines
        print("\n".join(lines), file=sys.stderr, flush=True)
    return environment(tree=tree, keep=ctx["keep"])


def environment(env=None, tree=None, keep=()):
    """Return the environment for the commands: env (default the driver's) less dropped() and LOCATIONS.

    No inherited variable chooses another repository, worktree or config file for git there. The operator's
    GIT_CONFIG_COUNT entries, GIT_AUTHOR_*, GIT_COMMITTER_* and the rest stay. git's credential helpers are reset to
    none by one more GIT_CONFIG_COUNT entry after the operator's own (git 2.31 and later), and git never prompts.
    OLDPWD is dropped and PWD names the tree, so neither says where the driver is.
    """
    env = dict(os.environ if env is None else env)
    located = {name for name in env if name.upper() == "OLDPWD" or name.upper() in LOCATIONS}
    for name in set(dropped(env, keep)) | located:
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
    loop_paths.trust_checkout(tree)  # made here, by this process: guarded as a verify checkout (config, hooks) at once
    loop_paths.trust_local(repo)  # the production repo this process was told to copy
    code, output = git(folder, "clone", "--quiet", "--no-checkout", "--no-hardlinks", repo, tree)
    if code != 0:
        raise Failed(f"cannot make a fresh checkout: {output}")
    if steps is None and git(tree, "cat-file", "-e", f"{commit}^{{commit}}")[0] != 0:
        # a clone of a shallow repository holds only what its branches reach: take the commit from the same folder
        git(tree, "fetch", "--quiet", "--update-shallow", repo, commit)
    for command in steps or (("checkout", "--quiet", "--detach", commit),):
        code, output = git(tree, *command)
        if code != 0:
            raise Failed(f"cannot check out {commit}: {output}")
    code, head = git(tree, "rev-parse", "--verify", "HEAD")
    if code != 0 or head.lower() != commit.lower():
        raise Failed(f"the fresh checkout is at {head[:12]}, not {commit[:12]}")
    return tree


def within(path, tree):
    """Say whether a path, resolved, is the tree or below it."""
    path, tree = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(tree))
    try:
        return os.path.commonpath([path, tree]) == tree
    except ValueError:  # another drive
        return False


def cut(tree):
    """Point origin (fetch and push) at a path that cannot exist and remove git's records of where it fetched from.

    Nothing is changed unless the git folder and the common git folder git resolves for the tree both lie inside the
    tree (a .git/commondir can name another repository's): never another repository.
    """
    try:  # the real git folder, as the loop's own reader validated it (git itself answers with its private copy)
        found = loop_paths.git_dirs(tree)
    except loop_paths.NotSet as error:
        raise Failed(str(error)) from error
    folder = found[0]
    for name, path in (("git folder", folder), ("common git folder", found[-1])):
        if not within(path, tree):
            raise Failed(f"the checkout's {name} {path} is outside the checkout {tree}; nothing was changed")
    for command in (("remote", "set-url", "origin", NO_REMOTE), ("remote", "set-url", "--push", "origin", NO_REMOTE)):
        code, output = git(tree, *command)
        if code != 0:
            raise Failed(f"cannot cut the checkout's origin before the tests run: {output}")
    for name in TRACES:
        path = os.path.join(folder, name)
        try:
            if os.path.isdir(path):
                loop_paths.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
        except OSError as error:
            raise Failed(f"cannot remove {name} from the checkout: {error.strerror}")


class NoShell(Failed):
    """No shell this system has can run the command: the command could not run, which is not a failing suite."""


def shell(env=None):
    """Return the bash commands run in: on PATH, else /bin/bash or /usr/bin/bash; on Windows Git Bash beside git (never
    WSL's bash); None when there is none. Never /bin/sh: dash exits 0 for `false &> x`, a false green."""
    path = (os.environ if env is None else env).get("PATH")
    if os.name != "nt":
        found = shutil.which("bash", path=path)
        for candidate in ([found] if found else []) + ["/bin/bash", "/usr/bin/bash"]:
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
        return None
    found = shutil.which("git", path=path)
    if not found:
        return None
    # git.exe sits in <Git>\cmd or \bin, and a process started from Git Bash finds <Git>\mingw64\bin's first
    top = os.path.dirname(os.path.realpath(found))
    for _ in range(3):  # as far as <Git>\mingw64\libexec\git-core, and never up to the drive's own bin
        top = os.path.dirname(top)
        if top == os.path.dirname(top):
            break
        for candidate in (os.path.join(top, "bin", "bash.exe"), os.path.join(top, "usr", "bin", "bash.exe")):
            if os.path.isfile(candidate):
                return candidate
    return None


def command_argv(command, env=None):
    """Return the argv an approved command runs as, read the way the gate judged it; raise NoShell when none can.

    A program on PATH with plain arguments (letters, digits and _ . / : , + @ = - only) runs as those words with no
    shell. Anything else (a builtin, an assignment, quoting, an operator, a .bat or .cmd program on Windows) runs as
    `<bash> -c <command>` with shell(), as the gate reads it; with no bash only the plain commands run.
    cmd.exe and PowerShell are never chosen, though a .bat or .cmd program bash starts runs in cmd.exe.
    """
    words = command.split()
    program = shutil.which(words[0], path=(os.environ if env is None else env).get("PATH")) if words else None
    if program and all(PLAIN_WORD.fullmatch(word) for word in words) and not (
            os.name == "nt" and program.lower().endswith((".bat", ".cmd"))):
        return words
    found = shell(env)
    if not found:
        raise NoShell(f"`{command}` could not run: it needs bash and none was found"
                      + (" (Git Bash beside git)" if os.name == "nt" else " (on PATH, /bin/bash or /usr/bin/bash)"))
    return [found, "-c", command]
