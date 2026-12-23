"""`onboard.py doctor --fix`: install what this machine lacks with its own package manager, once, at one Allow.

A person's step (person_step.STEPS): in an agent's shell it runs only on the app's permission prompt, whose text names
each package (`preview`); in a person's terminal it asks y/N, and with no terminal it installs nothing. The fix is built
from the failing lines alone, from fixed package names, by argv with no shell: `apt-get install -y` on Debian, Ubuntu
and WSL, `brew install` where brew is present, `winget install --source winget` on Windows. Never a download piped to a
shell, never a third-party repository, never a package for a line that passes, never anything on a platform this table
does not know. Root is needed for apt-get: run as root, or through `sudo -n` when `sudo -n true` succeeds; otherwise the
one line is printed for the person, who types it once. A password is never stored, asked for or piped.
"""
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

import interpreter
import loop_paths
import onboard_doctor as doctor
import onboard_remote
import person_step
from check_backlog_scope import agent_signal

ORDER = ("interpreter", "git", "gh")  # the failing lines that have a known safe fix, in the order they are installed
PACKAGES = {  # manager -> check name -> package: the only names this module ever installs
    "apt": {"interpreter": "python3", "git": "git", "gh": "gh"},
    "brew": {"interpreter": "python", "git": "git", "gh": "gh"},
    "winget": {"interpreter": "Python.Python.3.12", "git": "Git.Git", "gh": "GitHub.cli"},
}
INSTALL = {  # the whole of each manager's command: the packages are appended, one command for each in winget
    "apt": ["apt-get", "install", "-y"], "brew": ["brew", "install"],
    "winget": ["winget", "install", "-e", "--source", "winget", "--id"],
}
OFFICIAL = {"apt": "apt-get (the system's own repositories)", "brew": "brew (its own formulae)",
            "winget": "winget (its own source)"}
DEBIAN = ("debian", "ubuntu")
SECONDS = 1800
AUTH = ["gh", "auth", "setup-git"]  # gh writes its credential helper for github.com into the person's git config
AUTH_WHAT = ("run `gh auth setup-git` (gh's own credential helper for github.com in your git config, so the loop's "
             "git can read an https GitHub remote)")


def found(name):
    """Return the path of a program as the loop starts it: git and gh outside the project, another as PATH has it."""
    return interpreter.present(name) if name in ("git", "gh") else shutil.which(name)


@dataclass
class Host:
    """What the fix reads of this machine; a test passes its own."""

    system: str = field(default_factory=platform.system)
    which: object = found
    os_release: object = None  # the text of /etc/os-release; None reads the file
    is_root: bool = field(default_factory=lambda: hasattr(os, "geteuid") and os.geteuid() == 0)

    def __post_init__(self):
        """Read /etc/os-release on Linux when no text was given (None); a test's own text, even empty, is kept."""
        if self.os_release is None:
            self.os_release = ""
            if self.system == "Linux":
                try:
                    with open("/etc/os-release", encoding="utf-8") as handle:
                        self.os_release = handle.read(20000)
                except OSError:
                    pass


def manager(host):
    """Return the one official package manager this machine's fix table knows ("apt", "brew", "winget"), else None."""
    if host.system == "Linux":
        ids = set()
        for row in host.os_release.splitlines():
            key, _, value = row.partition("=")
            if key in ("ID", "ID_LIKE"):
                ids.update(value.strip().strip("\"'").lower().split())
        return "apt" if ids & set(DEBIAN) and host.which("apt-get") else None
    if host.system == "Darwin":
        return "brew" if host.which("brew") else None
    if host.system == "Windows":
        return "winget" if host.which("winget") else None
    return None


def commands(kind, packages):
    """Return the install commands, each an argv with no shell: one for apt and brew, one for each package in winget."""
    if not packages:
        return []
    if kind == "winget":
        return [INSTALL[kind] + [one] for one in packages]
    return [INSTALL[kind] + list(packages)]


def plan(results, host):
    """Return what a fix would do for these doctor results: the manager, the failing checks it covers, the packages and
    commands, and the failing lines it cannot fix (they stay printed). Only a failing line yields a package."""
    kind = manager(host)
    failing = [one["name"] for one in results if one["state"] == "fix"]
    covered = [name for name in ORDER if name in failing and (name != "gh" or host.which("gh") is None)]
    if kind is None:
        covered = []
    packages = [PACKAGES[kind][name] for name in covered] if kind else []
    signed = any(one["name"] == "gh" and one["state"] == "pass" for one in results)
    return {"manager": kind, "covered": covered, "packages": packages, "commands": commands(kind, packages),
            "left": [name for name in failing if name not in covered], "sudo": kind == "apt" and not host.is_root,
            "auth": signed and host.which("gh") is not None and not any(
                one["name"] == "fetch" and one["state"] == "pass" for one in results)
            and onboard_remote.gh_helper_missing()}


def text(todo, sudo=False):
    """Return the one fix as the person reads it: the commands joined, each with `sudo -n` when it needs it."""
    return "; ".join([" ".join((["sudo", "-n"] if sudo else []) + argv) for argv in todo["commands"]]
                     + ([" ".join(AUTH)] if todo.get("auth") else []))


def preview(host=None):
    """Return the prompt's sentence: which packages the fix installs on this machine, from local checks only (the app
    shows it at the permission prompt, so it reads no network)."""
    host = host or Host()
    results = doctor.machine(None)
    if host.which("gh") is None:
        results.append(doctor.line("gh", "fix", "gh is not installed", doctor.GITHUB))
    todo = plan(results, host)
    auth = host.which("gh") is not None and onboard_remote.gh_helper_missing()  # signed in is read at the run
    if not todo["commands"] and not auth:
        return "nothing: no package is installed (no failing line here has a known safe fix; each stays printed)"
    if not todo["commands"]:
        return AUTH_WHAT + ", only when gh is signed in and the fetch check does not pass; no package is installed"
    how = ("through `sudo -n`, only when sudo needs no password (else the line is printed for you to run once)"
           if todo["sudo"] else "as it is")
    return (f"install {', '.join(todo['packages'])} with {OFFICIAL[todo['manager']]} and nothing else, run {how}: "
            f"{text(todo, todo['sudo'])}" + (f"; then, only when gh is signed in, {AUTH_WHAT}" if auth else "")
            + f". No download is piped to a shell, no third-party repository is added, and "
            "no password is stored, asked for or piped")


def sudo_works(run):
    """Return True when `sudo -n true` succeeds: sudo asks for no password here (a password prompt has no terminal)."""
    try:
        return run(["sudo", "-n", "true"], capture_output=True, text=True, timeout=30, check=False,
                   input="").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def execute(todo, run, say):
    """Run the one fix; return True when every command succeeded. Without root and without a passwordless sudo, print
    the line for the person and run nothing."""
    sudo = todo["sudo"] and bool(todo["commands"])
    if sudo and not sudo_works(run):
        say("doctor --fix: nothing was installed: sudo needs your password, which this never stores, asks for or "
            "pipes. Run this once in your own terminal, then run doctor again:")
        say("    " + " ".join(["sudo"] + todo["commands"][0]))
        return False
    for argv in todo["commands"] + ([AUTH] if todo.get("auth") else []):
        line = (["sudo", "-n"] if sudo and argv is not AUTH else []) + argv
        say("doctor --fix: running: " + " ".join(line))
        try:
            done = run(line, executable=interpreter.started(line), capture_output=True, text=True, timeout=SECONDS,
                       check=False, input="")
        except (OSError, subprocess.SubprocessError) as error:
            say(f"doctor --fix: failed: {error}")
            return False
        if done.returncode != 0:
            tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
            say(f"doctor --fix: failed (exit {done.returncode}): " + " | ".join(tail))
            if todo["manager"] == "apt":
                say("doctor --fix: if apt cannot find a package, its list is old: run `sudo apt-get update` once")
            return False
    return True


def terminal_allow(question):
    """Ask the person at their own terminal; return True only for an answer of y or yes, never when there is none."""
    if not (sys.stdin and sys.stdin.isatty()):
        return False
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def fix(args, argv, stop=None, host=None, run=subprocess.run, ask=terminal_allow, say=print):
    """The doctor's checks, then the one fix for the failing lines that have one, at the person's Allow, then the
    checks again; return the doctor's exit code (0 when none needs a fix). `argv` is the line the grant names."""
    host = host or Host()
    signal = agent_signal()
    if signal:  # the app's prompt is the Allow: a grant for this exact line, used before anything else happens
        why = person_step.use_grant("onboard.py", argv, os.getcwd())
        if why:
            say(person_step.refusal("doctor --fix", signal, why))
            return 1
    results = doctor.checks(args.repo, stop)
    doctor.show(results)
    todo = plan(results, host)
    if not todo["commands"] and not todo["auth"]:
        say("doctor --fix: nothing was installed: " + (
            "no failing line has a known safe fix on this machine; the fixes above stay yours" if todo["left"] else
            "no line needs a fix"))
        return 1 if todo["left"] else 0
    helper = todo["auth"] and any(one["name"] == "fetch" and "gh auth setup-git" in one["text"] for one in results)
    left = [name for name in todo["left"] if not (helper and name == "fetch")]  # the fix is for that line
    if left:
        say("doctor --fix: these stay printed fixes (no safe automatic form): " + ", ".join(left))
    if not signal:
        say("doctor --fix: the one fix: " + text(todo, todo["sudo"] and bool(todo["commands"]))
            + (" (installs " + ", ".join(todo["packages"]) + ")" if todo["packages"] else ""))
        if not ask("Allow it? [y/N] "):
            say("doctor --fix: nothing was installed: no Allow (this needs a terminal to answer at, or run the line "
                "above yourself)")
            return 1
    if not execute(todo, run, say):
        return 1
    say("doctor --fix: " + ("installed " + ", ".join(todo["packages"]) if todo["packages"] else "done")
        + (", ran `gh auth setup-git`" if todo["auth"] else "")
        + "; a tool may need a new terminal to be found. Checking again:")
    loop_paths.ACCOUNT.clear()  # the settings the fix wrote: the second look reads them, not what was read before
    again = doctor.checks(args.repo, stop)
    doctor.show(again)
    return 1 if any(one["state"] == "fix" for one in again) else 0
