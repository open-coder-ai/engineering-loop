"""Gate: the words of sed, awk and grep that are program text or a pattern, not paths (RUN3-GATE b)."""
import re

from gate_awk_regex import regex_end
from gate_layout2_base import quoted
from gate_shell_split import split_heredocs
from gate_trust_scripts import held_names

SED = frozenset({"sed", "gsed"})
AWK = frozenset({"awk", "gawk", "mawk", "nawk"})
GREP = frozenset({"grep", "egrep", "fgrep"})
VALUED = {
    "sed": ("-e", "-f", "-l", "--expression", "--file", "--line-length"),
    "awk": ("-F", "-f", "-v", "-e", "--field-separator", "--file", "--assign", "--source"),
    "grep": ("-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D", "--regexp", "--file", "--max-count", "--context",
             "--after-context", "--before-context", "--label", "--include", "--exclude", "--exclude-dir",
             "--binary-files", "--directories", "--devices", "--exclude-from"),
}
TEXT = {"sed": ("-e", "--expression"), "awk": ("-F", "--field-separator", "-e", "--source"),
        "grep": ("-e", "--regexp")}


def kind(program):
    """Return sed, awk or grep for a program name of that family, else ''."""
    return "sed" if program in SED else "awk" if program in AWK else "grep" if program in GREP else ""


# what may stand before the / that opens a regular expression in awk (a keyword counts); after a name, a number or ]
# the / divides; after anything else the gate does not guess
BEFORE_REGEX = frozenset(("", "(", "{", "}", ",", ";", "!", "~", "&", "|", "?", ":", "=", "+", "-", "*", "%", "^",
                          "<", ">", "\n", "print", "printf", "return", "case", "do", "else"))
AWK_TOKEN = re.compile(r"""(?P<skip>[ \t\r]+|\\\n|\#[^\n]*)|(?P<string>"(?:\\.|[^"\\\n])*")|(?P<word>[\w.]+)
                          |(?P<sign>\+\+|--|.|\n)""", re.VERBOSE | re.DOTALL)

def awk_operators_blanked(program):
    """Return an awk program with each comment, and each ~ outside a string and a regular expression (there it is the
    match operator), made a blank. A program this cannot follow to its end is returned as it is."""
    out, before, at = [], "", 0
    while at < len(program):
        if program[at] == "/" and before in BEFORE_REGEX:
            end = regex_end(program, at)
            if end is None:
                return program
            out.append(program[at:end])
            before, at = "value", end
            continue
        found = AWK_TOKEN.match(program, at)
        token, kind = found[0], found.lastgroup
        if token == '"' or token == "/" and not (before == "]" or before == "value" or re.match(r"[\w.]", before)):
            return program
        out.append(" " if token == "~" or token.startswith("#") else token)  # an operator, or a comment
        if kind != "skip":
            before = "value" if kind == "string" else token
        at = found.end()
    return "".join(out)


def operators_blanked(program, word):
    """Return a program text or pattern word without the ~ that names no folder: awk's operator, or one that stands
    alone in a grep pattern, which grep opens nothing for. sed can run a shell, so its text is left as it is."""
    if kind(program) == "awk":
        return awk_operators_blanked(word)
    return re.sub(r"(?<!\S)!?~(?!\S)", " ", word) if kind(program) == "grep" else word


def program_text(program, args):
    """Return the words of a simple command that are the program text or pattern of sed, awk or grep, or the value of
    awk's -F (and -e): not paths. A file operand, a -f file and a -i or -v word are not returned."""
    family = kind(program)
    if not family:
        return set()
    found, texts, scripts, index = set(), TEXT[family], False, 0
    operands, files = [], set()
    while index < len(args):
        word = args[index]
        index += 1
        if word == "--":
            operands += args[index:]
            break
        if word.startswith("--") and "=" in word:
            name, _, value = word.partition("=")
            if name in texts:
                found.update((word, value))
                scripts = True
            elif name in ("--file", "--exclude-from"):
                files.add(value)
                scripts = scripts or name == "--file"
            continue
        if word in VALUED[family]:
            if index < len(args):
                if word in texts:
                    found.add(args[index])
                elif word in ("-f", "--file", "--exclude-from"):
                    files.add(args[index])
                scripts = scripts or word in ("-e", "-f", "--expression", "--file", "--regexp", "--source")
                index += 1
            continue
        match = re.match(r"^(-[A-Za-z])(.+)$", word)
        if match and match.group(1) in VALUED[family] and not word.startswith("--"):
            if match.group(1) in ("-F", "-e"):
                found.update((word, match.group(2)))
            scripts = scripts or match.group(1) in ("-e", "-f")
            continue
        if word.startswith("-") and word != "-":
            continue
        operands.append(word)
    if operands and not scripts:
        found.add(operands[0])
        operands = operands[1:]
    found = {word for word in found if word}
    found.update(piece for word in list(found) for piece in quoted(word))  # the gate also reads a program's pieces
    return {word for word in found if word not in operands and word not in files}


# an awk call up to its program, as written: -F, -v name=value and -- with nothing the shell expands, then a quote
_WORD = r"""(?:'[^'\n]*'|[^\s'"$`*?{\[~;&|<>()\\]+)"""
AWK_CALL = rf"\b[gmn]?awk(?:[ \t]+(?:-F[ \t]*{_WORD}|-v[ \t]*\w+=(?:{_WORD})?|--))*[ \t]+"
TARGET = re.compile(r""">>?[&|]?[ \t]*("[^"]*"|[^\s;&|<>()]*)""")  # a redirect's target, quoted or bare


def awk_acts(program):
    """Say whether an awk program's text can write a file or run a command: a redirect or a pipe (`>=` and `||` are
    comparisons), system(), gawk's @ (an indirect call, @load, @include), or a line continued in a word."""
    plain = program.replace("||", " ").replace(">=", " ")
    return bool(re.search(r"[>|@]|system|\\\n", plain))


def awk_sends(program):
    """Say whether an awk program's text sends something out: a print redirected or piped, a command read, system()."""
    plain = program.replace("||", " ").replace(">=", " ")
    return bool(re.search(r"\bprintf?\b[^;}\n]*[>|]|\|&|\|\s*getline|\bsystem\s*\(", plain))


def as_written(program, source):
    """Say whether every mention of an awk program in the line is one whole single-quoted word after an awk call whose
    words are written out: a shell variable before it could be any option."""
    calls = re.findall(rf"{AWK_CALL}'{re.escape(program)}'(?![^\s;&|)<>])", source)
    return "'" not in program and len(calls) == source.count(program) > 0


def targets_known(source):
    """Say whether every redirect of a command line writes to a place the gate can read: written out, or built from
    names the same line assigns once and in plain."""
    held = held_names(source)
    for target in TARGET.findall(re.sub(r"'[^']*'", "''", source)):
        if "`" in target or target.startswith(("~+", "~-")):
            return False
        if "$" in re.sub(r"\$\{?(\w+)\}?", lambda found: "" if found[1] in held else "$", target):
            return False
    return True


# an awk by its bare name at the start of a command, with nothing before it that sets or wraps
BARE_AWK = re.compile(r"(?:^|[;&|\n(]|\b(?:then|do|else)\b)[ \t]*[gmn]?awk(?=[ \t])(?![ \t]*\()")
# what can give a name another meaning later in the same line: the search path, a function's text read at run time,
# an alias, a builtin or a hashed program of that name
RENAMES = re.compile(r"\b(?:PATH|hash|enable|eval|source|shopt|alias)\b|printf[ \t]+-v|BASH_(?:CMDS|ALIASES)"
                     r"|(?:^|[;&|\n({!]|\b(?:then|do|else|time|command|builtin)\b)[ \t]*\.[ \t]")


def own_name(source):
    """Say whether every awk of a command line is the one its bare name finds: each mention is a plain call at the
    start of a command, and nothing in the line can give the name another meaning. Quotes and backslashes are dropped
    first, so no spelling hides a word; a program that holds one of those words is refused with them."""
    if "$'" in source:
        return False
    line = re.sub(r"""[\\'"]""", "", source.replace("\\\n", ""))
    return not RENAMES.search(line) and line.count("awk") == len(BARE_AWK.findall(line))


def awk_reads(args, source):
    """Say whether an awk command only reads the files it names: its program is written out in the line and can neither
    write nor run, its only options are -F and -v, no variable of awk's own is set, and its redirects can be read."""
    if re.search(r"AWK\w*\+?=", source) or not targets_known(source):  # GAWK_PERSIST_FILE, AWKPATH and the like
        return False
    if not own_name(source):
        return False
    at = 0
    while at < len(args) and args[at].startswith("-") and args[at] != "-":
        word = args[at]
        if word == "--":
            at += 1
            break
        if word[:2] not in ("-F", "-v"):
            return False
        at += 1 if word[2:] else 2
    if at >= len(args) or not as_written(args[at], source) or awk_acts(args[at]):
        return False
    return not any(word.startswith("-") and word != "-" for word in args[at + 1:])


AWK_STRING = re.compile(r'"((?:\\.|[^"\\\n])*)"')


# programs whose text or typed commands write files that the gate's other rules do not read out of them
EDITORS = frozenset({"ed", "red", "ex", "vi", "vim", "nvim", "gvim", "view", "vimdiff"})
PHP = frozenset({"php"})


def write_targets(program, words, source, handed=()):
    """Return the words that may name a file a program's text writes: for an awk that sends output or runs a command,
    the words in its strings and the values handed to it; for php, the words of its arguments; for an editor, the
    words of the commands it is given, on the line, before a pipe or in a heredoc. Only a word that reads as a path."""
    if kind(program) == "awk":
        texts = [literal for word in words if awk_sends(word) for literal in AWK_STRING.findall(word)]
        texts += list(handed)
    elif program in PHP:
        texts = list(words)
    elif program in EDITORS:
        texts = list(words) + [part for part in re.split(r"&&|\|\||;|\n", source)
                               if re.search(rf"(?:^|[|\s/]){re.escape(program)}(?:\s|$)", part)]
        texts += split_heredocs(source)[1]
    else:
        return []
    parts = (part for text in texts for part in re.split(r"""[\s'"(){},;|&<>=]+|\\n""", text))
    return list(dict.fromkeys(part for part in parts if part.strip("/.~") and not re.search(r"[*?\[$`]", part)
                              and ("/" in part or part.startswith("~") or part.endswith((".json", ".lock")))))


def data_reaching(word, folder, wanted, contains, names_of):
    """Return the word (as a list) when program text names a wanted place: it holds one of `contains`, or a part of it
    split at spaces resolves to a wanted path. A part with a glob (the `.*` of a regex) is not matched on disk and a
    lone slash (awk -F/) is no folder; a path the text spells (`w /a/b`) is still judged. names_of resolves a word."""
    if any(place in word for place in contains):
        return [word]
    parts = [part for part in word.split() if not re.search(r"[*?\[]", part) and not re.fullmatch(r"[/\\]+", part)]
    if awk_sends(word):  # what it sends out or runs may be in a string, its path closed by a quote and a bracket
        parts += [part for literal in AWK_STRING.findall(word) for part in literal.split()
                  if ("/" in part or "~" in part) and not re.search(r"[*?\[]", part) and part.strip("/")]
    return [word] if any(wanted(path) for part in parts for path in names_of(part, folder)) else []


# the separator option of the plain text tools: (flags without a value that may stand before it, flags that take one,
# the separator's letter, its long name); tr has no option of this kind, its operands are sets
SEPARATORS = {"cut": ("nsz", "bcdf", "d", "--delimiter"), "sort": ("bdfghiMmnrRsuVz", "koSTt", "t",
              "--field-separator"),
              "paste": ("sz", "d", "d", "--delimiters"), "column": ("tnexJ", "scoNHRlOE", "s", "--separator"),
              "join": ("iz", "t12jeoav", "t", "")}
TO_A_FILE = re.compile(r"\d*[<>]+&?")


def separated(program, args):
    """Return a text tool's words without a lone slash that only separates fields: the value of its separator option, or
    a set of tr, which opens no file. A slash in any other place stays, a file named or redirected among them."""
    if program == "tr":
        return [word for at, word in enumerate(args) if word != "/" or at and TO_A_FILE.fullmatch(args[at - 1])]
    if program not in SEPARATORS:
        return list(args)
    plain, valued, letter, long = SEPARATORS[program]
    dropped, at = set(), 0
    while at < len(args) and args[at] != "--":
        word = args[at]
        short = re.fullmatch(rf"-[{plain}]*?([{valued}])(.*)", word)
        if long and word == long:
            short_value, separates = "", True
        elif long and word == long + "=/":
            short_value, separates = "/", True
        elif short:
            short_value, separates = short[2], short[1] == letter
        else:
            at += 1
            continue
        if separates and short_value == "/":
            dropped.add(at)
        elif separates and not short_value and args[at + 1:at + 2] == ["/"]:
            dropped.add(at + 1)
        at += 1 if short_value else 2
    return [word for at, word in enumerate(args) if at not in dropped]
