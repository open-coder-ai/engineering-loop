"""Read the wrappers the gate names as each one reads its own words: GNU getopt (bundles, abbreviations, values)."""
import re

# Each wrapper: short letters (":" after a letter takes a value, "::" one only attached), long options ("" none,
# "=" a value attached or the next word, "?" one only after "="), and whether it reads options after its operands.
SPECS = {
    "sudo": ("Aa:BbC:c:D:Eeg:Hh::iKklNnPp:R:r:SsT:t:U:u:Vv", {
        "askpass": "", "auth-type": "=", "background": "", "bell": "", "close-from": "=", "login-class": "=",
        "chdir": "=", "preserve-env": "?", "edit": "", "group": "=", "set-home": "", "help": "", "host": "=",
        "login": "", "remove-timestamp": "", "reset-timestamp": "", "list": "", "non-interactive": "",
        "preserve-groups": "", "prompt": "=", "chroot": "=", "role": "=", "stdin": "", "shell": "", "type": "=",
        "command-timeout": "=", "other-user": "=", "user": "=", "version": "", "validate": ""}, False),
    "env": ("0C:iS:u:v", {"ignore-environment": "", "null": "", "unset": "=", "chdir": "=", "split-string": "=",
                         "block-signal": "?", "default-signal": "?", "ignore-signal": "?",
                         "list-signal-handling": "", "debug": "", "help": "", "version": ""}, False),
    "nice": ("n:", {"adjustment": "=", "help": "", "version": ""}, False),
    "nohup": ("", {"help": "", "version": ""}, False),
    "stdbuf": ("i:o:e:", {"input": "=", "output": "=", "error": "=", "help": "", "version": ""}, False),
    "setsid": ("cfwhV", {"ctty": "", "fork": "", "wait": "", "help": "", "version": ""}, False),
    "flock": ("sexnoFuw:E:c:hV", {"shared": "", "exclusive": "", "unlock": "", "nonblock": "", "nb": "",
                                  "close": "", "no-fork": "", "timeout": "=", "wait": "=",
                                  "conflict-exit-code": "=", "command": "=", "verbose": "", "help": "",
                                  "version": ""}, False),
    "taskset": ("apchV", {"all-tasks": "", "pid": "", "cpu-list": "", "help": "", "version": ""}, False),
    "chrt": ("abdD:fiphmoP:rRT:vV", {"all-tasks": "", "batch": "", "deadline": "", "fifo": "", "idle": "",
                                     "help": "", "max": "", "other": "", "pid": "", "rr": "", "reset-on-fork": "",
                                     "sched-runtime": "=", "sched-period": "=", "sched-deadline": "=",
                                     "verbose": "", "version": ""}, False),
    "ionice": ("c:n:p:P:tu:hV", {"class": "=", "classdata": "=", "pid": "=", "pgid": "=", "ignore": "",
                                 "uid": "=", "help": "", "version": ""}, False),
    "timeout": ("fk:ps:v", {"foreground": "", "kill-after": "=", "preserve-status": "", "signal": "=",
                            "verbose": "", "help": "", "version": ""}, False),
    "time": ("af:o:pqvV", {"append": "", "format": "=", "output": "=", "portability": "", "quiet": "",
                           "verbose": "", "help": "", "version": ""}, False),
    "watch": ("bCcd::eghn:pq:rtwxv", {"beep": "", "color": "", "no-color": "", "differences": "?", "errexit": "",
                                      "chgexit": "", "equexit": "=", "help": "", "interval": "=", "precise": "",
                                      "no-rerun": "", "no-title": "", "no-wrap": "", "no-linewrap": "",
                                      "exec": "", "version": ""}, False),
    "script": ("aB:c:eE:fI:O:o:qm:T:t::Vhw", {"append": "", "command": "=", "echo": "=", "return": "",
                                             "flush": "", "force": "", "log-in": "=", "log-out": "=",
                                             "log-io": "=", "log-timing": "=", "logging-format": "=",
                                             "output-limit": "=", "quiet": "", "timing": "?", "version": "",
                                             "help": ""}, True),
    "su": ("c:fg:G:lmpPs:w:hV", {"command": "=", "session-command": "=", "fast": "", "group": "=",
                                 "supp-group": "=", "login": "", "preserve-environment": "", "pty": "", "shell": "=",
                                 "whitelist-environment": "=", "help": "", "version": ""}, True),
    "exec": ("cla:", {}, False),
    "command": ("pvV", {}, False),
    "builtin": ("", {}, False),
}
DURATION = re.compile(r"^\s*\+?(?:(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|0[xX](?:[0-9a-fA-F]+\.?[0-9a-fA-F]*|"
                      r"\.[0-9a-fA-F]+)(?:[pP][+-]?\d+)?|[iI][nN][fF](?:[iI][nN][iI][tT][yY])?)[smhd]?$")
MASK = re.compile(r"^(?:0[xX])?[0-9a-fA-F,]+$")
CPU_LIST = re.compile(r"^[0-9][0-9,:\-]*$")
COMMANDS = ("command", "session-command")


def kinds(short):
    """Return {letter: "", "=" or "?"} of a getopt short-option string."""
    found, index = {}, 0
    while index < len(short):
        letter, index = short[index], index + 1
        colons = len(short[index:]) - len(short[index:].lstrip(":"))
        found[letter] = "" if colons == 0 else "=" if colons == 1 else "?"
        index += colons
    return found


def long_name(typed, longs):
    """Return the long option a --typed word is: exactly, or as the only one it abbreviates; else None."""
    if typed in longs:
        return typed
    found = [name for name in longs if typed and name.startswith(typed)]
    return found[0] if len(found) == 1 else None


def options(wrapper, tokens, split):
    """Return ([(option, value)], operands) as the wrapper's getopt reads its words, or None when one is unknown.

    split turns env's -S string into words, which env then reads as its own words again.
    """
    short, longs, permute = SPECS[wrapper]
    letters, found, operands, index = kinds(short), [], [], 0
    tokens = list(tokens)
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token == "--":
            return found, operands + tokens[index:]
        if not token.startswith("-") or token == "-":
            if not permute:
                return found, operands + tokens[index - 1:]
            operands.append(token)
            continue
        if token.startswith("--"):
            typed, equals, value = token[2:].partition("=")
            name = long_name(typed, longs)
            if name is None or equals and longs[name] == "":
                return None
            if longs[name] == "=" and not equals:
                if index >= len(tokens):
                    return None
                value, index = tokens[index], index + 1
            found.append((name, value if equals or longs[name] == "=" else None))
        else:
            for position, letter in enumerate(token[1:], 1):
                if letter not in letters:
                    return None
                rest = token[position + 1:]
                if letters[letter] == "":
                    found.append((letter, None))
                    continue
                if letters[letter] == "=" and not rest:
                    if index >= len(tokens):
                        return None
                    rest, index = tokens[index], index + 1
                found.append((letter, rest or None))
                break
        if wrapper == "env" and found and found[-1][0] in ("S", "split-string"):
            tokens[index:index] = split(found.pop()[1] or "")
    return found, operands


def unwrap(wrapper, tokens, split):
    """Return the words of the command a wrapper runs (none when it runs no command), or None when it is unreadable.

    split turns a command string (su -c, script -c, flock -c, watch's joined words, env -S) into words.
    """
    if wrapper == "nice" and tokens and re.match(r"^-[-+]?\d+$", tokens[0]):
        tokens = tokens[1:]
    read = options(wrapper, tokens, split)
    if read is None:
        return None
    found, rest = read
    named = {name for name, _ in found}
    given = [value for name, value in found if name in ("c", *COMMANDS) and value is not None]
    if wrapper in ("su", "script"):
        return split(given[-1]) if given else []
    if wrapper == "sudo" and "h" in named and not dict(found)["h"] and rest and "=" not in rest[0]:
        rest = rest[1:]
    if wrapper == "flock":
        if given:
            return split(given[-1])
        rest = rest[1:]
        return split(rest[1]) if rest[:1] in (["-c"], ["--command"]) and len(rest) > 1 else rest
    if wrapper == "watch":
        return rest if named & {"x", "exec"} else split(" ".join(rest))
    if wrapper in ("taskset", "chrt") and named & {"p", "pid"}:
        return rest[2:] if wrapper == "taskset" else rest[1:]
    positional = {"timeout": DURATION, "chrt": re.compile(r"^\d+$"),
                  "taskset": CPU_LIST if named & {"c", "cpu-list"} else MASK}.get(wrapper)
    if positional is not None and rest:
        if not positional.match(rest[0]):
            return None
        rest = rest[1:]
    return rest
