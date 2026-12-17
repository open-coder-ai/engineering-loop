"""Command-line checks for check_backlog.py: a launcher word and the commands a project lists."""
import re


COMMAND_PREFIX = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./-]*( [A-Za-z0-9_./-]+)*$")
COMMAND_FORMAT = "a program name followed by plain words of letters, digits, '-', '_', '.', '/'"
TOOL_NAMES = ("bash", "read", "edit", "write", "glob", "grep", "webfetch", "websearch", "skill", "agent", "task",
              "notebookedit", "todowrite")


SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "env", "pwsh", "powershell", "cmd")
LAUNCHER = re.compile(r"\.(?:exe|cmd|bat|com)$", re.IGNORECASE)  # bash.exe, git.cmd: the same program
BARE = ("git", "gh")
INTERPRETER = re.compile(r"^python[0-9.]*$")
OTHER_INTERPRETERS = ("perl", "node", "ruby", "php", "awk", "gawk", "nawk", "lua", "deno", "bun", "tclsh")
WRAPPERS = ("command", "xargs", "nice", "sudo", "doas", "su", "timeout", "exec", "nohup", "time", "setsid", "stdbuf",
            "ionice", "chroot", "find", "busybox", "watch", "parallel", "eval", "source", ".", "builtin", "script",
            # launchers: each runs the program that follows it, fetched or contained as it may be
            "npx", "uvx", "bunx", "nix-shell", "strace", "flock", "chrt", "taskset", "unbuffer", "firejail",
            "systemd-run", "ssh")
LAUNCHER_SUBCOMMANDS = (("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("pdm", "run"), ("hatch", "run"),
                        ("conda", "run"), ("pixi", "run"), ("npm", "exec"), ("pnpm", "dlx"), ("yarn", "dlx"),
                        ("pipx", "run"), ("mise", "exec"), ("direnv", "exec"), ("docker", "run"))


def prefix_problem(entry):
    """Return why a command prefix still grants too much (bare git/gh, shell, wrapper, bare interpreter), else None."""
    words_ = entry.split(" ")
    first = LAUNCHER.sub("", re.split(r"[\\/]", words_[0])[-1]).lower()
    second = words_[1] if len(words_) > 1 else ""
    if first in SHELLS:
        return f"'{first}' starts a shell or changes the environment of any command that follows"
    if first in WRAPPERS:
        return f"'{first}' runs whatever command follows it, so the prefix grants any command"
    if (first, second) in LAUNCHER_SUBCOMMANDS and len(words_) == 2:
        return f"'{entry}' runs whatever program follows it, so the prefix grants any command; name the program"
    if first in BARE:
        if not second or second.startswith("-"):
            return f"'{entry}' lets a session run any {first} command or change its configuration; name the subcommand"
    elif INTERPRETER.match(first) or first in OTHER_INTERPRETERS:
        module = first.startswith("python") and second == "-m" and len(words_) > 2
        if not module and (not second or second.startswith("-")):
            return f"'{entry}' runs code the person did not read; name a script path"
    return None


def command_findings(text):
    """Return one finding per entry on the 'Commands allowed without a prompt' line that is not a plain prefix."""
    found = re.search(r"Commands allowed without a prompt:\s*(.*)$", text, re.MULTILINE)
    value = found.group(1).split("<!--")[0] if found else ""
    entries = re.findall(r"`([^`]+)`", value) or [part.strip(" []") for part in value.split(",")]
    result = []
    for entry in (name for name in entries if name and name.lower() not in ("none", "list")):
        word = entry.split(" ")[0]
        if not COMMAND_PREFIX.match(entry) or word.startswith("-") or word.lower() in TOOL_NAMES \
                or word.startswith("mcp__"):
            result.append(f"preflight.md: '{entry}' is not a plain command prefix ({COMMAND_FORMAT})")
        elif prefix_problem(entry):
            result.append(f"preflight.md: '{entry}' is too broad: {prefix_problem(entry)}; name the subcommand, "
                          "such as 'git status' or 'python3 -m unittest'")
    return result
