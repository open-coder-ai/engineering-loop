"""Gate: small readers of a command's text the reading rules share: a date's format, mktemp's template, where a
simple command starts and ends, and a splitter that counts its work against the hook's clock."""
import bisect
import re
import shlex

import gate_base_clock
from gate_base_clock import CLOCK, OutOfTime

# date's format, as a value the gate may stand in for anywhere: conversions and separators, no literal letter (a
# literal could spell a program's name), and no option but -u and -d STRING.
DATE_FORMAT = re.compile(r"^\+(?:%[-_0^#]?[A-Za-z%]|[-:_./ ,T0-9])+$")

# What each construct the gate does not read is called in a refusal (gate_unread.refusals).
NAMES = {"$(": "a command substitution $(...)", "`": "a backtick command substitution",
         "$((": "arithmetic $((...)) with a name bash evaluates again",
         "<(": "a process substitution <(...)", ">(": "a process substitution >(...)"}


TEXT_FILTERS = ("cut", "tr", "grep")  # read their input and write to stdout, whatever the options

ORDERERS = ("sort", "uniq")  # the same, without -o, --output, --compress-program and uniq's output file

MKTEMP_TEMPLATE = re.compile(r"^(?:/tmp/|/var/tmp/)?[A-Za-z0-9_.-]*X{3,}[A-Za-z0-9_.-]*$")

STAND_IN_TEMP = "/tmp/tmp.XXXXXXXXXX"


ARITHMETIC = re.compile(r"\([\w\s+*/%()<>&|^~!=?:,-]*\)")


def arithmetic(inner, before):
    """Say whether the text inside $(( )) is plain arithmetic: numbers, operators and names set to a literal number.

    Bash evaluates a variable's value again inside arithmetic (a value `a[$(cmd)]` runs cmd), so a name passes only when
    the command text before it assigned it a plain number (n=0); it then holds a number, or what n=$((n+1)) makes of it.
    """
    if not ARITHMETIC.fullmatch(inner) or re.search(r"\d[A-Za-z_]|[<>&|]{3}", inner):
        return False
    return all(re.search(rf"(?<![\w$]){name}=\d+(?![\w$(])", before)
               for name in set(re.findall(r"(?<![\w$])[A-Za-z_]\w*", inner)))


def command_start(breaks, start):
    """Return the last break before start. breaks is sorted: scan adds each one as it reads on, in order."""
    return breaks[bisect.bisect_left(breaks, start) - 1]

def command_end(breaks, end, length):
    """Return the first break at or after end, else length."""
    index = bisect.bisect_left(breaks, end)
    return breaks[index] if index < len(breaks) else length

def dates(rest):
    """Say whether the words after date only name a time to show: -u, -d STRING, and format words starting with +."""
    index = 0
    while index < len(rest):
        word = rest[index]
        if word in ("-d", "--date"):
            index += 1
            if index >= len(rest):
                return False
        elif not (word in ("-u", "--utc") or word.startswith(("+", "--date="))):
            return False
        index += 1
    return True

def date_value(rest):
    """Return the stand-in for a date that prints one formatted time (digits, names and separators), else None."""
    formats = [word for word in rest if word.startswith("+")]
    return "1" if dates(rest) and len(formats) == 1 and DATE_FORMAT.match(formats[0]) else None

def temp_template(rest):
    """Return the path mktemp makes when it is made under the temporary folder (the stand-in for it), else None."""
    flags = [word for word in rest if word.startswith("-")]
    named = [word for word in rest if not word.startswith("-")]
    if not set(flags) <= {"-d", "-t"} or len(named) > 1:
        return None
    if not named:
        return STAND_IN_TEMP
    if not MKTEMP_TEMPLATE.match(named[0]) or ".." in named[0]:
        return None
    return named[0] if named[0].startswith("/") else f"/tmp/{named[0]}" if "-t" in flags else None

def ticking_split(text):
    """Return shlex.split(text), counting each character read against the hook's clock (OutOfTime when it is spent)."""
    lexer = shlex.shlex(gate_base_clock.TickingText(text), posix=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    return list(lexer)


MAX_SUBSTITUTIONS = 200  # one call's command and process substitutions the gate reads; a hand-written call holds < 20


def limit_substitutions(count):
    """Refuse a command with more substitutions than the gate reads, in the hook's one line for a command over its time
    (every substitution is a command the gate runs the rules on, so the time grows with their number)."""
    if count > MAX_SUBSTITUTIONS:
        CLOCK["expired"] = True
        raise OutOfTime(f"the command holds {count} command or process substitutions and the gate reads at most "
                        f"{MAX_SUBSTITUTIONS} in one call")


def filter_reads(name, rest):
    """Return whether a text filter reads only (cut, tr, grep; sort and uniq without an output file), None for any
    other program."""
    if name in TEXT_FILTERS:
        return True
    if name in ORDERERS:
        return not any(word.startswith(("--output", "--compress")) or word == "--" or (
            word.startswith("-") and not word.startswith("--") and "o" in word) for word in rest) and (
                name == "sort" or len([word for word in rest if not word.startswith("-")]) <= 1)
    return None


SHELLS = ("sh", "bash", "dash", "zsh", "ksh")


def shell_arguments(rest):
    """Return (index of the first word after a shell's options, whether -c was given): as loop_gate reads them."""
    index, command = 0, False
    while index < len(rest):
        token = rest[index]
        if token == "--":
            index += 1
            break
        if len(token) < 2 or token[0] not in "-+":
            break
        index += 1
        if token.startswith("--"):
            index += 1 if token in ("--rcfile", "--init-file") else 0
            continue
        for letter in token[1:]:
            index += 1 if letter in "oO" else 0
            command = command or letter == "c" and token[0] == "-"
    return index, command


def runs_shell(words, program_name):
    """Say whether the words run a shell or eval, directly or behind env or command (and their options)."""
    while words and program_name(words[0]) in ("env", "command"):
        words = words[1:]
        while words and (words[0].startswith("-") or "=" in words[0]):
            words = words[1:]
    return bool(words) and (program_name(words[0]) in SHELLS or words[0] == "eval")


def positional(tokens, program_name):
    """Return the shell's name when the words are sh|bash|dash|zsh|ksh -c SCRIPT with arguments after it, else None."""
    name = program_name(tokens[0]) if tokens else ""
    if name not in SHELLS:
        return None
    index, command = shell_arguments(tokens[1:])
    return name if command and index + 1 < len(tokens) - 1 else None


SEARCHES = re.compile(r"(?<![\w.-])(?:grep|rg)(?![\w.-])")
BESIDE = ("grep", "rg", "head", "tail", "wc", "cat", "ls", "echo")
RUNS_OPTION = ("--pre", "-O", "--open-files-in-pager")  # an option of a search that starts a program


def without_patterns(command):
    """Return the line with the pattern of each plain text search taken out: what a search looks for changes nothing.

    Only for a line that is nothing but searches and a few programs that print, joined by ; && || or a pipe, with no
    substitution, redirection, assignment or second line. Any other line is returned as it is, and read whole."""
    if not SEARCHES.search(command) or re.search(r"[$`<>\n\\(){}]", command):
        return command
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split, lexer.commenters = True, ""
        tokens = list(lexer)
    except ValueError:
        return command
    said, words = [], []
    for token in [*tokens, ";"]:
        if token not in (";", "&&", "||", "|"):
            if set(token) <= set(";&|"):
                return command
            words.append(token)
            continue
        start = 2 if words[:2] == ["git", "grep"] else 1 if words[:1] in (["grep"], ["rg"]) else 0
        if words and not (start or words[0] in BESIDE) or any(word.startswith(RUNS_OPTION) for word in words):
            return command
        if start:
            at = next((at for at in range(start, len(words)) if not words[at].startswith("-")), None)
            words = words if at is None else words[:at] + words[at + 1:]
        said += [shlex.join(words), token]
        words = []
    return " ".join(said)
