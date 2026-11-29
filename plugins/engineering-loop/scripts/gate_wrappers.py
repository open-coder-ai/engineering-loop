"""Read the wrappers the gate names as each one reads its own words: GNU getopt (bundles, abbreviations, values)."""
import re
import shlex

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


EXPANDED = re.compile(r"[$`*?\[{\n]")
SAFE_WORD = re.compile(r"^[A-Za-z0-9_./:@=+,%~^-]+$")
# Programs that take their words as data, never as a command to run: "echo git push" runs no git.
DATA = ("echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "cat", "less", "more", "head", "tail", "wc",
        "sort", "uniq", "cut", "tr", "test", "[", "[[", "true", "false", ":", "man", "which", "whereis", "type",
        "help", "apropos", "read", "git", "gh")
MODELLED = ("trap", "coproc", "xargs", "parallel", "find", "eval", "source", ".")  # the gate reads these itself
PUSHES = ("push", "send-pack", "http-push")


def shell(text):
    """Return the words of a shell running a command string, which the gate reads like sh -c."""
    return ["sh", "-c", text]


def in_folder(folder, rest):
    """Return the words of a command run in another folder (env -C, sudo -D), as sh -c of a cd and the command.

    Each word is quoted again, so a space, a quote or a backslash in it reads as it did; None when a word holds an
    expansion the shell made before the wrapper ran ($, a backquote, a glob or a brace), which the gate cannot read.
    """
    if any(EXPANDED.search(word) for word in [folder, *rest]):
        return None
    return shell(f"cd -- {shlex.quote(folder)} && {shlex.join(rest)}") if rest else []


def named_folders(tokens):
    """Return the folders the words of a wrapped command name for where it runs: a wrapper's -C, -D or --chdir, and
    each git -C, --git-dir, --work-tree and cd after it, as typed; the gate judges the command in each one."""
    found, index = [], 0
    while index < len(tokens):
        token, following = tokens[index], tokens[index + 1] if index + 1 < len(tokens) else ""
        flag, equals, value = token.partition("=")
        if flag in ("-C", "-D", "--chdir", "--git-dir", "--work-tree", "cd", "pushd") and not equals and following:
            found.append(following)
            index += 1
        elif flag in ("--chdir", "--git-dir", "--work-tree") and equals:
            found.append(value)
        elif re.match(r"^-[CD].", token):
            found.append(token[2:])
        index += 1
    return found


def unwrap(wrapper, tokens, split):
    """Return the words of the command a wrapper runs (none when it runs no command), or None when it is unreadable.

    A command string (su -c, script -c, flock -c, watch's words) comes back as sh -c of that string, so every
    command in it is read; env -S splits its string into words, as env does. split turns a string into words.
    """
    tail = None
    if wrapper == "su" and "--" in tokens:
        tokens, tail = tokens[:tokens.index("--")], tokens[tokens.index("--") + 1:]
    if wrapper == "nice" and tokens and re.match(r"^-[-+]?\d+$", tokens[0]):
        tokens = tokens[1:]
    read = options(wrapper, tokens, split)
    if read is None:
        return None
    found, rest = read
    named = {name for name, _ in found}
    given = [value for name, value in found if name in ("c", *COMMANDS) and value is not None]
    if wrapper == "su":
        return shell(given[-1]) if given else ["sh", *tail] if tail else []
    if wrapper == "script":
        return shell(given[-1]) if given else []
    moves = {"env": ("C", "chdir"), "sudo": ("D", "chdir")}.get(wrapper, ())  # sudo -C is --close-from
    folder = [value for name, value in found if name in moves]
    if wrapper == "sudo" and "h" in named and not dict(found)["h"] and rest and "=" not in rest[0]:
        rest = rest[1:]
    if wrapper == "flock":
        if given:
            return shell(given[-1])
        rest = rest[1:]
        return shell(rest[1]) if rest[:1] in (["-c"], ["--command"]) and len(rest) > 1 else rest
    if wrapper == "watch":
        return rest if named & {"x", "exec"} else shell(" ".join(rest)) if rest else []
    if wrapper in ("taskset", "chrt") and named & {"p", "pid"}:
        return rest[2:] if wrapper == "taskset" else rest[1:]
    positional = {"timeout": DURATION, "chrt": re.compile(r"^\d+$"),
                  "taskset": CPU_LIST if named & {"c", "cpu-list"} else MASK}.get(wrapper)
    if positional is not None and rest:
        if not positional.match(rest[0]):
            return None
        rest = rest[1:]
    return in_folder(folder[-1], rest) if folder and folder[-1] else rest


SHELLS = ("sh", "bash", "dash", "zsh", "ksh")


def substituted_push(name, text):
    """Say whether, in a command's text, the program is followed by a substitution and then a push word: the
    splitter cuts a piece at the $( of an unquoted substitution, so the words after it are not in the program's own."""
    pattern = (rf"(?<![\w/-]){re.escape(name)}(?![\w-])[^;&|\n]*?(?:\$\(|`)[^;&\n]*?"
               rf"(?<![\w-])(?:{'|'.join(PUSHES)})(?![\w-])")
    return re.search(pattern, text) is not None


FOLDER_PROGRAMS = ("unshare", "nsenter", "systemd-run")  # not modelled as wrappers, but each can set the folder


def working_folder(name, words):
    """Return the folder unshare -w/--wd, nsenter -w<dir>/--wd=<dir> or systemd-run --working-directory names among
    a program's own words: "" when it names none (or -d, the same folder), None when it cannot be told (nsenter -w
    alone takes the target process's folder)."""
    found = ""
    for at, word in enumerate(words):
        following = words[at + 1] if at + 1 < len(words) else None
        flag, equals, value = word.partition("=")
        if name == "unshare" and word in ("-w", "--wd"):
            found = following
        elif name == "unshare" and (re.match(r"^-w.", word) or flag == "--wd" and equals):
            found = value if equals else word[2:]
        elif name == "nsenter" and word in ("-w", "--wd"):
            found = None
        elif name == "nsenter" and (re.match(r"^-w.", word) or flag == "--wd" and equals):
            found = value if equals else word[2:]
        elif name == "systemd-run" and word == "--working-directory":
            found = following
        elif name == "systemd-run" and flag == "--working-directory" and equals:
            found = value
    return found


def hidden(tokens, program, text=""):
    """Return how a program the gate does not read may run git: ("git", at), ("shell", at), ("wrapper", at),
    ("unread", at) or None.

    From the word at, the rest is a git command (git or */git), a shell (sh, bash, ..., busybox sh), a wrapper the
    gate reads (env, sudo, ...: the rest is read again as a command, so a folder it sets is kept), or, for a word
    that is not plain literal text with a push word after it, a command the gate cannot read.
    """
    if program(tokens[0]) in DATA + MODELLED or program(tokens[0]).startswith("git-"):
        return None
    for at, token in enumerate(tokens[1:], 1):
        name = program(token)
        if (name in SPECS or name in FOLDER_PROGRAMS) and not any(re.search(r"[$`]", word) for word in tokens[at:]):
            return "wrapper", at
        if name == "git" or name in ("git-push", "git-send-pack", "git-http-push"):
            return "git", at
        if name in SHELLS or name == "busybox" and program(tokens[at + 1] if at + 1 < len(tokens) else "") in SHELLS:
            return "shell", at + (name == "busybox")
        if not SAFE_WORD.match(token) and any(word in PUSHES for word in tokens[at + 1:]):
            return "unread", at
        if token.endswith("$") and at == len(tokens) - 1 and substituted_push(program(tokens[0]), text):
            return "unread", at
    return None


def parallel_commands(rest, values):
    """Return the shell command lines parallel runs for its ::: arguments: its command with each argument, or each
    argument alone when it gives no command ({} takes the argument's place)."""
    index = 0
    while index < len(rest) and rest[index].startswith("-") and rest[index] not in (":::", "::::"):
        index += 2 if rest[index] in values else 1
    stop = next((at for at in range(index, len(rest)) if rest[at] in (":::", "::::")), len(rest))
    command, arguments = " ".join(rest[index:stop]), [word for word in rest[stop:] if word not in (":::", "::::")]
    if not command:
        return arguments
    return [command.replace("{}", word) if "{}" in command else f"{command} {word}" for word in arguments]
