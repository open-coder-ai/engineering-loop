"""Gate: a command that only reads stops counting as a read when the line gives its name another meaning, hands awk
a path as a value its program sends on, or gives git a program to run. Asked about only for the plugin's own files."""
import functools
import os
import re

import gate_commands
import gate_readings
from gate_once import once
from gate_programtext import awk_sends
from gate_shell_env import DECLARING, KEYWORDS
from gate_shell_split import read_again, simple_commands, substitutions, without_heredocs
from gate_shell_words import inner_command, program_name, words

PREFIXES = (*KEYWORDS, "command", "builtin")
ASSIGNS = re.compile(r"^(\w+)(\+?)=(.*)$", re.DOTALL)
TABLES = re.compile(r"^BASH_(?:ALIASES|CMDS)(?:\[([^\]]*)\])?\+?=")
SYSTEM_FOLDERS = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/opt/homebrew/bin")
BUILTINS = ("echo", "printf", "pwd", "test", "[", "[[", "true", "false")  # the shell's own: no search path
STARTS = ("BASH_ENV", "LD_PRELOAD", "LESSOPEN", "LESSCLOSE")  # a value here is a file or a program to run
PARENTHESES = [(1, ""), (0, ""), (-1, "")]  # what the splitter makes of the () after a function's name
PLAIN_PAGER = re.compile(r"^\s*(?:less|more|cat|head|tail)(?:[ \t]+-[\w=-]+)*\s*$")
PAGER_KEY = re.compile(r"^(?:core\.pager|pager\..+)$", re.IGNORECASE)
INCLUDE_KEY = re.compile(r"^include(?:if\..+)?\.path$", re.IGNORECASE)
GREP_PAGER = re.compile(r"^(?:-[nilLvwhHIcqEGPFpWarzo]*O|--open[\w-]*=)(.+)$")
NO_FILE = ("", os.devnull, "/dev/null", "NUL")
ABSOLUTE = re.compile(r"^(?:/|(?:~|\$HOME|\$\{HOME\})(?:/|$))")  # a PATH entry that names one folder from anywhere

# The refusals for a read that is not taken as one; each names the plugin's file, as PLUGIN_REFUSAL does.
REFUSED = " ({name} is in the engineering-loop plugin this gate runs from, or holds it)."
UNSURE = ", so the gate cannot tell that it only reads: run the read in a call of its own"
RENAMED = "`{how}` is given another meaning in this line (a function, an alias, PATH)" + UNSURE + REFUSED
GIVEN = "`{how}` is given a program to run in this line" + UNSURE + REFUSED
HANDED = ("`{how}` is handed a path as a value by a program that writes or runs something, so the gate cannot tell "
          "that it only reads: give the path to a command that only prints" + REFUSED)


def commands(line):
    """Return parsed(line) for the reading of backslashes in force."""
    return parsed(line, gate_readings.READING["git_bash"])


@functools.lru_cache(maxsize=64)
def parsed(line, git_bash):  # git_bash: the two readings of a Windows line are kept apart
    """Return (assignments, words) for every simple command of a line, those in substitutions and trap scripts
    included; a function definition comes as ([], ["function", name])."""
    pieces = simple_commands(without_heredocs(line))
    found = []
    for at, (_, text, _) in enumerate(pieces):
        for inner in substitutions(text):
            found += commands(read_again(inner))
        tokens = words(text)
        if tokens and [(depth, body.strip()) for depth, body, _ in pieces[at + 1:at + 4]] == PARENTHESES:
            found.append(([], ["function", tokens[-1]]))
        assigned = []
        while tokens and (tokens[0] in PREFIXES or ASSIGNS.match(tokens[0])):
            if ASSIGNS.match(tokens[0]):
                assigned.append(tokens[0])
            tokens = tokens[1:]
        if tokens[:1] and (tokens[0] in DECLARING or program_name(tokens[0]) in ("env", "sudo")):
            assigned += [word for word in tokens[1:] if "=" in word]
        inner = tokens[1] if tokens[:1] == ["trap"] and tokens[1:] else inner_command(tokens) if tokens else None
        if inner:
            found += commands(inner)
        found.append((assigned, tokens))
    return tuple(found)


def redefined(name, line):
    """Say whether a line defines the name itself: a function, an alias, a hashed or built-in program of that name."""
    key = ("redefined", name, line, gate_readings.READING["git_bash"])
    return once(key, lambda: defines(name, line))


def can_define(assigned, tokens):
    """Say whether a command is of a kind that can give any name a meaning: the only ones defines reads."""
    return tokens[:1] in (["function"], ["alias"], ["hash"], ["enable"]) \
        or any(word.startswith("BASH_") for word in (*assigned, *tokens))


def defines(name, line):
    """Return redefined's answer, read from the line's commands."""
    key = ("defining", line, gate_readings.READING["git_bash"])
    for assigned, tokens in once(key, lambda: tuple(found for found in commands(line) if can_define(*found))):
        head, rest = tokens[:1], tokens[1:]
        built = any("$" in word or "`" in word for word in rest)
        if head == ["function"] and rest and program_name(rest[0]) == name:
            return True
        aliases = [(word.partition("=")[0], "=" in word) for word in rest]  # the name, and whether the word sets it
        if head == ["alias"] and any("$" in left or "`" in left or sets and program_name(left) == name
                                     for left, sets in aliases):
            return True
        pinned = head == ["hash"] and any(re.match(r"-\w*p", word) for word in rest)  # -p FILE, -pFILE, -lp FILE
        if (head == ["enable"] or pinned) and (built or name in rest):
            return True
        for word in (*assigned, *tokens):
            table = TABLES.match(word)
            if table and (table[1] is None or table[1] == name or "$" in table[1]):
                return True
            if word.startswith(f"BASH_FUNC_{name}%%"):
                return True
    return False


def front_only(value):
    """Say whether a PATH value keeps $PATH and puts only absolute, ~ or $HOME folders in front of it."""
    entries = value.split(":")
    kept = next((at for at, entry in enumerate(entries) if entry in ("$PATH", "${PATH}")), None)
    return kept is not None and all(ABSOLUTE.match(entry) for entry in entries[:kept])


def searches_elsewhere(assigned, tokens):
    """Say whether one command changes what a bare name runs: PATH unset, or set other than by adding absolute folders
    in front or any after, a file bash reads on start (BASH_ENV), a preloaded library, or a program less runs on each
    file."""
    for word in assigned:
        match = ASSIGNS.match(word)
        if not match:
            continue
        name, more, value = match.groups()
        keeps = value.startswith(":") if more else front_only(value)
        if name == "PATH" and not keeps or name in STARTS and value:
            return True
        if value == "PATH" and "-n" in tokens:  # declare -n: another name for PATH
            return True
    head, rest = tokens[:1], tokens[1:]
    if head == ["unset"]:
        return "PATH" in rest
    if head and head[0] in ("read", "mapfile", "readarray", "getopts"):
        return "PATH" in rest
    if head in (["for"], ["select"]):
        return rest[:1] == ["PATH"]
    return head == ["printf"] and "-v" in rest and "PATH" in rest


def another_meaning(word, reader, line):
    """Say whether the program word of a command may run something other than what its name says.

    For any program: the line defines that name. For one that only reads (reader), also: the line runs text built as
    it runs (eval), changes where names are looked up, or calls it by a path outside the system folders.
    """
    name = program_name(word)
    if redefined(name, line):
        return True
    if not reader:
        return False
    folder = os.path.dirname(word.replace("\\", "/"))
    if folder and folder not in SYSTEM_FOLDERS and not folder.endswith("/usr/bin"):
        return True
    evals, fed, moved = once(("lookups", line, gate_readings.READING["git_bash"]), lambda: lookups(line))
    return evals or (name not in BUILTINS or fed) and moved


def lookups(line):
    """Return what a line does to every name: (runs eval, feeds xargs, changes where names are looked up)."""
    listed = commands(line)
    return (any(tokens[:1] and tokens[0] == "eval" for _, tokens in listed),
            any(tokens[:1] == ["xargs"] for _, tokens in listed),  # what a builtin prints may reach a searched name
            any(searches_elsewhere(*command) for command in listed))


def harmless(key, value):
    """Say whether a command setting's value runs nothing of the agent's: empty, no hooks, or a plain pager."""
    if value is None:
        return False
    if not value.strip() or key.lower() == "core.hookspath" and value in NO_FILE:
        return True
    if key.lower().startswith("pager.") and value.strip().lower() in gate_commands.BOOLEAN:
        return True  # pager.<command> takes a switch too
    return bool(PAGER_KEY.match(key) and PLAIN_PAGER.match(value))


def names_a_program(key, value):
    """Say whether a git setting gives git a program to run, or a file of settings that could."""
    if INCLUDE_KEY.match(key):
        return value not in NO_FILE
    return gate_commands.runs(key, value) and not harmless(key, value)


def variable_gives(name, value):
    """Say whether one assignment gives a git read a program to run."""
    if name == "GIT_EXTERNAL_DIFF":
        return bool(value.strip())
    if name in ("GIT_PAGER", "PAGER"):
        return value.strip() not in gate_commands.INERT and not PLAIN_PAGER.match(value)
    if name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        return value not in NO_FILE
    if name == "GIT_CONFIG_PARAMETERS":
        return bool(value)
    return bool(re.match(r"GIT_CONFIG_KEY_\d+$", name)) and bool(
        gate_commands.COMMAND_KEYS.match(value) or INCLUDE_KEY.match(value))


def git_given(word, args, line):
    """Say whether a git command that reads is given a program: by -c or --config-env, by a variable or a git config
    write in the line, or by grep's own pager option."""
    if any(names_a_program(key, value) for key, value in gate_commands.given_settings(args, line)):
        return True
    if word == "grep":
        pagers = [found[1] for found in map(GREP_PAGER.match, args) if found]
        if any(not PLAIN_PAGER.match(pager) for pager in pagers):
            return True
    for assigned, tokens in commands(line):
        if any(variable_gives(match[1], match[3]) for match in map(ASSIGNS.match, assigned) if match):
            return True
        if tokens[:1] and program_name(tokens[0]) == "git" and "config" in tokens:
            rest = [item for item in tokens[tokens.index("config") + 1:] if not item.startswith("-") and item != "set"]
            if any(not harmless(key, value) and (gate_commands.COMMAND_KEYS.match(key) or INCLUDE_KEY.match(key))
                   for key, value in zip(rest, rest[1:])):
                return True
    return False


def awk_handed(args, line):
    """Return the parts of the values an awk program is handed, when the program can send them on: a -v or --assign
    value, a var=value operand, or a variable it reads from ENVIRON. [] when its text only prints and reads."""
    values, texts, operands, unread, index = [], [], [], False, 0
    while index < len(args):
        word, follow = args[index], args[index + 1] if index + 1 < len(args) else ""
        index += 1
        option, equals, attached = word.partition("=") if word.startswith("--") else (word[:2], "", word[2:])
        if not word.startswith("-") or word == "-":
            operands.append(word)
            continue
        taken = attached if attached or equals else follow
        if option in ("-v", "--assign", "-F", "--field-separator", "-e", "--source", "-f", "--file", "-i",
                      "--include", "-E", "--exec", "-l", "--load"):
            index += 0 if attached or equals else 1
            if option in ("-v", "--assign"):
                values.append(taken.partition("=")[2])
            elif option in ("-e", "--source"):
                texts.append(taken)
            elif option not in ("-F", "--field-separator"):
                unread = True
    if not texts and not unread and operands:
        texts, operands = operands[:1], operands[1:]
    if not (unread or any(awk_sends(text) or "@" in text for text in texts)):
        return []
    values += [match[3] for match in map(ASSIGNS.match, operands) if match]
    if unread or any("ENVIRON" in text for text in texts):
        values += [match[3] for assigned, _ in commands(line) for match in map(ASSIGNS.match, assigned) if match]
    parts = [part for value in values for part in (value, *re.split(r"""[\s;|&<>()'"]+""", value))]
    return [part for part in dict.fromkeys(parts) if part and part != "/" and not re.search(r"[*?\[]", part)]
