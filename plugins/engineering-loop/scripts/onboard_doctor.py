"""`onboard.py doctor`: what the loop needs on this machine, before anything is made. Each line is a pass or one fix.
Read-only: it creates nothing, writes nothing and changes no setting."""
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request

import interpreter
import loop_md
import loop_paths
import onboard_remote as remote
import preflight_settings

PLUGIN_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".claude-plugin", "plugin.json")
MARKETPLACE = ("https://raw.githubusercontent.com/open-coder-ai/engineering-loop/main/plugins/engineering-loop/"
               ".claude-plugin/plugin.json")  # ENGINEERING_LOOP_MARKETPLACE_URL names another (a file: address too)
NETWORK = "https://api.github.com/"
ALWAYS, GITHUB, NEVER = "always", "github", "never"  # a fix stops a run: always, when it uses GitHub, never


def line(name, state, text, scope=NEVER):
    """Return one result: state is pass, fix or skip; scope says when a fix stops a run."""
    return {"name": name, "state": state, "text": text, "scope": scope}


def fetch(address, limit=5):
    """Return the text at an https or file address, or None when it cannot be read (a single short try)."""
    try:
        with urllib.request.urlopen(address, timeout=limit) as answer:  # noqa: S310 - an https or file address
            return answer.read(200000).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None


def version(text):
    """Return a plugin.json text's version as a tuple of numbers, or None."""
    try:
        return tuple(int(part) for part in json.loads(text)["version"].split("."))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def machine(stop):
    """The checks of the machine itself: platform, interpreter, git."""
    out = [line("platform", "fix", stop, ALWAYS) if stop else line("platform", "pass", f"{platform.system()} runs it")]
    words = interpreter.words()
    if interpreter.runs(words):
        out.append(line("interpreter", "pass", f"`{' '.join(words)}` (this is python {platform.python_version()})"))
    else:
        out.append(line("interpreter", "fix", "no python 3.9 or later starts as python3, python or `py -3`: install "
                        "python 3.9 or later", ALWAYS))
    try:
        argv = ["git", "--version"]
        said = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20, check=False).stdout
        out.append(line("git", "pass", said.strip() or "git answers"))
    except (OSError, subprocess.SubprocessError):
        out.append(line("git", "fix", "git is not installed or not in an absolute folder of PATH outside this "
                        "project: install git, then open a new terminal", ALWAYS))
    return out + shell()


def git_bash():
    """Return the POSIX shell Claude Code's Bash tool can use on Windows, or None. Best-effort: the one the person
    names, `sh` on PATH, or the one Git for Windows puts beside git (its installer adds only `cmd` to PATH). A
    `bash` on PATH is not taken: Windows' own is WSL's."""
    named = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if named and os.path.isfile(named):
        return named
    if found := shutil.which("sh"):
        return found
    git = shutil.which("git")
    folder = os.path.dirname(os.path.realpath(git)) if git else ""
    for root in (os.path.dirname(folder), os.path.dirname(os.path.dirname(folder))) if folder else ():
        for name in (os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "sh.exe")):
            if os.path.isfile(name):
                return name
    return None


def shell(windows=None):
    """Return the shell check's line on Windows, and none elsewhere (`sh` is part of the system there)."""
    if not (os.name == "nt" if windows is None else windows):
        return []
    found = git_bash()
    if found:
        return [line("shell", "pass", f"the Bash tool's POSIX shell is {found}")]
    return [line("shell", "fix", "no POSIX shell found for the agent's Bash tool: install Git for Windows (Git Bash) "
                 "from https://git-scm.com/download/win, then start a new session")]


def github():
    """The checks of GitHub: gh signed in (a real call), the network, the plugin against the marketplace."""
    login = remote.owner()
    out = [line("gh", "pass", f"gh is signed in as {login}") if login else line(
        "gh", "fix", "gh is not signed in (a real call to the GitHub API failed): run `gh auth login` in your own "
        "terminal, once, then run this again", GITHUB)]
    if login:
        out.append(line("network", "pass", "api.github.com answered gh"))
    else:
        out.append(line("network", "pass", "api.github.com answers") if fetch(NETWORK) is not None else line(
            "network", "fix", "api.github.com does not answer: check the connection, a VPN or a proxy", GITHUB))
    with open(PLUGIN_JSON, encoding="utf-8") as handle:
        here = version(handle.read())
    there = version(fetch(os.environ.get("ENGINEERING_LOOP_MARKETPLACE_URL") or MARKETPLACE) or "")
    shown = ".".join(map(str, here or ()))
    if here is None or there is None:
        out.append(line("plugin", "skip", f"version {shown or 'unknown'}: the marketplace's version could not be read"))
    elif here < there:
        out.append(line("plugin", "fix", f"version {shown} is behind the marketplace's {'.'.join(map(str, there))}: "
                        "update it from the /plugin menu, then start a new session"))
    else:
        out.append(line("plugin", "pass", f"version {shown} is the marketplace's latest"))
    return out


def remotes(repo):
    """The check that the loop's own git can read the remotes that already exist (project origin, specs origin)."""
    try:
        return remotes_read(repo)
    except loop_md.GitMissing:  # no git at all: the git line carries the fix, and this one cannot be checked
        return line("fetch", "skip", "not checked: git is not installed (the git line says what to do)")


def remotes_read(repo):
    """Return the remotes check, which raises GitMissing when there is no git to ask."""
    folders = {}
    root = loop_paths.production_root(repo)
    if root:
        folders["the project"] = root
    try:
        folders["the specs repo"] = loop_paths.resolve(repo)["specs"]
    except (loop_paths.NotSet, OSError, KeyError):
        pass
    bad, seen, fixes, unasked = [], [], [], []
    for what, folder in folders.items():
        code, address, _ = loop_paths.run_git(folder, "remote", "get-url", "origin")
        if code != 0 or not address:
            continue
        key = remote.own_way(folder) if what == "the project" else None
        if key:
            unasked.append(f"not checked: this project sets its own way to connect ({loop_md.shown(key)}); run "
                           "`git ls-remote origin` yourself")
            continue
        seen.append(what)
        if not remote.readable(folder, "origin"):
            bad.append(f"{what}'s remote {address}")
            fixes.append(remote.fix("<specs folder>", address, project=what == "the project"))
    if bad:
        return line("fetch", "fix", "the loop's own git cannot read " + "; ".join(bad) + ": "
                    + "; ".join(dict.fromkeys(fixes)), ALWAYS)
    if unasked:
        return line("fetch", "skip", "; ".join(unasked))
    return line("fetch", "pass", "the loop's own git reads the origin of " + " and ".join(seen) if seen else
                "no remotes yet: each one made is checked as it is made")


def hooks(repo):
    """Name each settings file, the person's own included, that switches hooks off; no line when none does."""
    try:
        root = loop_paths.production_root(repo) or repo
    except loop_md.GitMissing:
        root = repo
    own = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    files = [os.path.join(own, "settings.json"), *(os.path.join(root, *name.split("/"))
                                                  for name in preflight_settings.SETTINGS)]
    return [line("hooks", "fix", f"{loop_md.shown(path)} sets disableAllHooks, which switches the loop's gate off: "
                 "remove that line") for path in preflight_settings.hooks_off(files)]


def checks(repo, stop=None):
    """Return every result, in the order they print."""
    return machine(stop) + github() + [remotes(repo)] + hooks(repo)


def blocking(results, uses_github):
    """Return the results whose fix stops a run: always the machine's, GitHub's only for a run that uses GitHub."""
    return [one for one in results if one["state"] == "fix" and (
        one["scope"] == ALWAYS or (one["scope"] == GITHUB and uses_github))]


def show(results, out=sys.stdout):
    """Print each result as `doctor: pass: name: text` or `doctor: fix: name: text`."""
    for one in results:
        print(f"doctor: {one['state']}: {one['name']}: {one['text']}", file=out)
