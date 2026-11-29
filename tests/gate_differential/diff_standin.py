"""Gate differential harness stand-ins: git records its argv and does nothing; sudo, watch, script and time parse
their own options as the real tool does (getopt_long, per their man pages) and then exec the command they would run.

Invoked as: diff_standin.py <name> <argv...>. The log is the fixed path LOG, bound per command inside the namespace.
Real git is never run: inside the harness namespace every git binary is this stand-in.
"""
import json
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diff_git  # noqa: E402
from diff_getopt import getopt  # noqa: E402

LOG = "/opt/a1/log"  # bound per command to that command's own log
BUILTINS_FILE = os.path.join(os.environ.get("A1_WORK", ""), "builtins.txt")  # set by each launcher


def record(tool, argv, **extra):
    """Append one JSON line: the tool, its argv, the folder and the GIT_* environment."""
    entry = {"tool": tool, "argv": argv, "cwd": os.getcwd(),
             "env": {key: value for key, value in os.environ.items() if key.startswith("GIT_")}, **extra}
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def sh(command, args=()):
    """Run a shell command the way git and the wrappers do (sh -c)."""
    os.execvp("sh", ["sh", "-c", command, *args])


def git(argv, via=None):
    """Record a git call; run what git itself would run as a shell: a ! alias, rebase -x, submodule foreach."""
    record("git", argv, via=via)
    try:
        options, at = diff_git.parse_globals(argv)
    except (diff_git.GitError, diff_git.Exits):
        return 0
    if at is None:
        return 0
    for name, value in options:
        if name == "-C" and value:
            try:
                os.chdir(value)
            except OSError:
                return 128
    config = diff_git.config_of(options, os.environ)
    word, rest = argv[at], argv[at + 1:]
    with open(BUILTINS_FILE, encoding="utf-8") as handle:
        builtins = set(handle.read().split())
    alias = None if word in builtins else diff_git.is_alias(config, word)
    if alias is not None:
        if alias.startswith("!"):
            sys.stdout.flush()
            sh(alias[1:] + ' "$@"', [alias[1:], *rest])
        try:
            expanded = diff_git.split_cmdline(alias)
        except diff_git.GitError:
            return 0
        return git(argv[:at] + expanded + rest, via=f"alias {word}")
    if word == "rebase":
        for index, token in enumerate(rest):
            if token in ("-x", "--exec") and index + 1 < len(rest):
                sh(rest[index + 1])
            if token.startswith("--exec="):
                sh(token[len("--exec="):])
    if word == "submodule" and rest[:1] == ["foreach"]:
        tail = [token for token in rest[1:] if token not in ("--recursive", "-q", "--quiet")]
        if tail:
            sh(" ".join(tail))
    if word == "bisect" and rest[:1] == ["run"] and len(rest) > 1:
        os.execvp(rest[1], rest[1:])
    return 0


SUDO_SHORT = "+Aa:BbC:c:D:Eeg:Hh::iKklNnPp:R:r:SsT:t:U:u:Vv"
SUDO_LONG = {"askpass": 0, "auth-type": 1, "background": 0, "bell": 0, "close-from": 1, "login-class": 1,
             "chdir": 1, "preserve-env": 2, "edit": 0, "group": 1, "set-home": 0, "help": 0, "host": 1, "login": 0,
             "remove-timestamp": 0, "reset-timestamp": 0, "list": 0, "non-interactive": 0, "no-update": 0,
             "preserve-groups": 0, "prompt": 1, "chroot": 1, "role": 1, "stdin": 0, "shell": 0, "type": 1,
             "command-timeout": 1, "other-user": 1, "user": 1, "version": 0, "validate": 0}


def sudo(args):
    """sudo 1.9: options, then NAME=value words, then the command; -s or -i runs it through a shell."""
    try:
        options, rest = getopt(args, SUDO_SHORT, SUDO_LONG)
    except ValueError:
        return 1
    names = [name for name, _ in options]
    if any(name in ("-e", "--edit", "-l", "--list", "-v", "--validate", "-K", "-V", "--version", "--help")
           for name in names):
        return 0
    if any(name == "-h" and value is None for name, value in options):
        if rest and not rest[0].startswith("-") and "=" not in rest[0]:
            rest = rest[1:]
        else:
            return 0
    for name, value in options:
        if name in ("-D", "--chdir") and value:
            os.chdir(value)
    while rest and "=" in rest[0] and not rest[0].startswith("="):
        name, _, value = rest[0].partition("=")
        os.environ[name] = value
        rest = rest[1:]
    if any(name in ("-s", "--shell", "-i", "--login") for name in names):
        if rest:
            sh(" ".join(shlex.quote(word) for word in rest))
        return 0
    if not rest:
        return 1
    os.execvp(rest[0], rest)


WATCH_SHORT = "+bCcd::eghn:prtwxq:v"
WATCH_LONG = {"beep": 0, "color": 0, "no-color": 0, "differences": 2, "errexit": 0, "chgexit": 0, "interval": 1,
              "precise": 0, "no-rerun": 0, "no-title": 0, "no-wrap": 0, "exec": 0, "equexit": 1, "help": 0,
              "version": 0, "no-linewrap": 0}


def watch(args):
    """procps-ng watch 4.0: options, then the command, run once here: exec with -x, else sh -c of the words joined."""
    try:
        options, rest = getopt(args, WATCH_SHORT, WATCH_LONG)
    except ValueError:
        return 1
    if not rest or any(name in ("-h", "--help", "-v", "--version") for name, _ in options):
        return 0
    if any(name in ("-x", "--exec") for name, _ in options):
        os.execvp(rest[0], rest)
    sh(" ".join(rest))


SCRIPT_SHORT = "+aB:c:eE:fI:O:o:qm:T:t::Vhw"
SCRIPT_LONG = {"append": 0, "command": 1, "echo": 1, "return": 0, "flush": 0, "force": 0, "log-in": 1,
               "log-out": 1, "log-io": 1, "log-timing": 1, "logging-format": 1, "output-limit": 1, "quiet": 0,
               "timing": 2, "version": 0, "help": 0}


def script(args):
    """util-linux script 2.39: with -c it runs the command through the shell, else an interactive shell."""
    try:
        options, rest = getopt(args, SCRIPT_SHORT, SCRIPT_LONG)
    except ValueError:
        return 1
    commands = [value for name, value in options if name in ("-c", "--command")]
    if len(rest) > 1:
        return 1
    if commands:
        sh(commands[-1])
    return 0


TIME_SHORT = "+af:o:pqvV"
TIME_LONG = {"append": 0, "format": 1, "output": 1, "portability": 0, "quiet": 0, "verbose": 0, "version": 0,
             "help": 0}


def time_(args):
    """GNU time 1.9: options, then the command."""
    try:
        options, rest = getopt(args, TIME_SHORT, TIME_LONG)
    except ValueError:
        return 1
    if not rest or any(name in ("-V", "--version", "--help") for name, _ in options):
        return 0
    os.execvp(rest[0], rest)


def main():
    """Dispatch on the stand-in's name."""
    name, args = sys.argv[1], sys.argv[2:]
    if name == "git" or diff_git.dashed(name):
        sub = diff_git.dashed(name)
        return git(([sub] if sub else []) + args)
    record(name, args)
    return {"sudo": sudo, "watch": watch, "script": script, "time": time_, "gh": lambda _: 0}[name](args)


if __name__ == "__main__":
    sys.exit(main())
