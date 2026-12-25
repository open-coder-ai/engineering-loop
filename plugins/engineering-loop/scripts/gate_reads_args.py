"""Gate: a listing as a whole argument of a program that only reads, on a line that sends nothing on."""
import re
import shlex

from gate_reads import LITERAL, before_word, lists_paths, pipeline

# Programs with no option that writes a file or starts a program, whatever words a substitution hands them.
READERS = ("cat", "head", "tail", "wc", "ls", "grep")
INTO = ("wc", "head", "tail")  # what a pipe on such a line may lead to
JOINS = (";", "&&", "||", "|")
# the only options a git listing may have here: git takes a shortened long option, so none is left to a prefix
LISTING = ("--", "--name-only", "--name-status", "--cached", "--staged", "--others", "--modified",
           "--exclude-standard", "-r", "-z")
SIGNS = set(";&|<>()")
# Words after which a command's output, or a later command's, can go somewhere the words do not show.
ELSEWHERE = ("exec", "coproc", "do", "then", "else", "trap", "{", "}")


def sends_nothing_on(plain):
    """Say whether a line (its substitutions taken out) has no redirect but 2>&1, no group, and pipes only into a
    program that counts or cuts."""
    plain = re.sub(r"(?<![^\s;&|])2>&1(?![^\s;&|])", " ", plain)
    if "$'" in plain:
        return False
    lexer = shlex.shlex(plain, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    for token, following in zip(tokens, [*tokens[1:], ""]):
        if token in ELSEWHERE or set(token) <= SIGNS and token and token not in JOINS:
            return False
        if token == "|" and following not in INTO:
            return False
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


def to_a_reader(text, plain, sub, breaks):
    """Say whether a listing of names is a whole argument of cat, head, tail, wc, ls or grep, written as a bare first
    word, and the line sends nothing on."""
    if sub["body"] or not only_names(sub["inner"]):
        return False
    found = before_word(text, sub["start"], sub["end"], sub["quoted"], breaks)
    if not found or found[1] or not found[0]:
        return False
    return found[0][0] in READERS and sends_nothing_on(plain)
