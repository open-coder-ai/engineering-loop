"""Gate: a listing as a whole argument of a program that only reads, on a line that sends nothing on; and a line
whose eval defines a function, after which no word is what it reads as."""
import re
import shlex

from gate_reads import LITERAL, before_word, lists_paths, pipeline
from gate_shell_split import without_heredocs

# a longer line, or one with more substitutions or more places where a command ends, is not read this way
MOST_LINE, MOST_SUBS, MOST_BREAKS = 4096, 8, 32
EVAL = re.compile(r"(?:^|[;&|\n({]|\b(?:then|do|else)[ \t])[ \t]*(?:(?:builtin|command)[ \t]+)?eval[ \t]")
DEFINES = re.compile(r"(?<![\w$.-])[\w.-]+\s*\(\s*\)\s*[{(]|(?<![\w.-])function[ \t]+[\w.-]+")
# Programs with no option that writes a file or starts a program, whatever words a substitution hands them.
READERS = ("cat", "head", "tail", "wc", "ls", "grep")
INTO = ("wc", "head", "tail")  # what a pipe on such a line may lead to
JOINS = (";", "&&", "||", "|")
# the only options a git listing may have here: git takes a shortened long option, so none is left to a prefix
LISTING = ("--", "--name-only", "--name-status", "--cached", "--staged", "--others", "--modified",
           "--exclude-standard", "-r", "-z")
SIGNS = set(";&|<>()")
# the words that may start a command on such a line: none changes what a later word runs or where output goes
STARTS = (*READERS, "cd", "echo", "git", "pwd", "test", "true")


def sends_nothing_on(plain):
    """Say whether a line (its substitutions taken out) is commands that start with one of STARTS, with no redirect
    but 2>&1, no group, and pipes only into a program that counts or cuts."""
    plain = re.sub(r"(?<![^\s;&|])2>&1(?![^\s;&|])", " ", plain).replace("\n", " ; ")
    if "$'" in plain:
        return False
    lexer = shlex.shlex(plain, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    starts = True
    for token, following in zip(tokens, [*tokens[1:], ""]):
        if token in JOINS:
            if token == "|" and following not in INTO:
                return False
            starts = True
            continue
        if token and set(token) <= SIGNS or starts and token not in STARTS:
            return False
        starts = False
    return True


def only_names(inner):
    """Say whether a substitution is one command that only lists names: git's path listing, ls, or which of one word,
    every word as written (a glob apart)."""
    commands = pipeline(inner)
    if not commands or len(commands) != 1:
        return False
    if lists_paths(inner):
        return all(word in LISTING for word in commands[0][2:] if word.startswith("-"))
    if commands[0][0] not in ("ls", "which"):
        return False
    return all(LITERAL.match(word.replace("*", "").replace("?", "") or "x") for word in commands[0][1:])


def defines_by_eval(command):
    """Say whether a line runs eval and, its quotes aside, goes on to define a function."""
    flat = re.sub(r"[\"'\\]", "", without_heredocs(command))
    found = EVAL.search(flat)
    return bool(found) and bool(DEFINES.search(flat, found.end()))


def to_a_reader(text, plain, sub, layout):
    """Say whether a listing of names is a whole argument of cat, head, tail, wc, ls or grep, written as a bare first
    word, and the line sends nothing on."""
    if len(text) > MOST_LINE or len(layout["subs"]) > MOST_SUBS or len(layout["breaks"]) > MOST_BREAKS:
        return False
    if sub["body"] or not only_names(sub["inner"]):
        return False
    found = before_word(text, sub["start"], sub["end"], sub["quoted"], layout["breaks"])
    if not found or found[1] or not found[0]:
        return False
    return found[0][0] in READERS and sends_nothing_on(plain)
