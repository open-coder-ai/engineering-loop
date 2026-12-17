"""The loop gate's reading of a command line for the removers and writers in it: scan, aim, literal, changes."""
import re

import gate_folders
from gate_records_base import BUILT, WRITERS


NAMED_REFUSAL = ("protected record: this command names {name} and also holds {how}. The gate does not follow a loop, a "
           "function, a variable, `set --` or `while read` to see which file a remover or a writer gets, so a command "
           "that names one of the loop's records, or a file git keeps its refs in, together with one is refused "
           "whole. Read the record in a command of its own (cat, ls, stat and git log pass).")


class Mark:
    """A place in a command line that is no word: the end of a simple command, a backtick, or a > before its file."""


END, TICK, INTO = Mark(), Mark(), Mark()
UNPLAIN = re.compile(r"[$*?\[]")  # a word the shell builds or matches at run time
FEEDERS = ("xargs", "parallel", "-exec", "-execdir", "-ok", "-okdir")  # they hand a program words the line lacks


def scan(command):
    """Return (the words of a command line with a Mark where a simple command ends, at a backtick and before a
    redirect's file; whether a > or >> writes to a word a variable or a substitution builds).

    No grammar: quotes and backslashes are dropped, and a word ends at a blank or at one of ; | & ( ) < > and a
    backtick, in a heredoc body and a comment too.
    """
    words, word, built, index, size = [], [], False, 0, len(command)

    def flush(mark=None):
        if word:
            words.append("".join(word))
            word.clear()
        if mark:
            words.append(mark)

    while index < size:
        char = command[index]
        if char == "\\" and index + 1 < size:
            word += [] if command[index + 1] == "\n" else [command[index + 1]]
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            end = size if end < 0 else end
            word.append(command[index + 1:end])
            index = end + 1
        elif char == '"':
            index += 1
            while index < size and command[index] != '"':
                index += 1 if command[index] == "\\" and command[index + 1:index + 2] in ('"', "\\", "$", "`") else 0
                word.append(command[index:index + 1])
                index += 1
            index += 1
        elif char == ">":
            flush()
            index += 2 if command[index + 1:index + 2] in (">", "|") else 1
            copy = re.match(r"&(?:\d+|-)", command[index:])  # 2>&1 copies a descriptor and names no file
            if copy:
                index += copy.end()
                continue
            words.append(INTO)
            target = re.match(r"[ \t]*(\S*)", command[index:]).group(1)
            built = built or not target.startswith("&") and bool(BUILT.search(target))
        elif char in " \t\r<":
            flush()
            index += 1
        elif char in "\n;|&()`":
            flush(TICK if char == "`" else END)
            index += 1
        else:
            word.append(char)
            index += 1
    flush()
    return words, built


def pieces(command):
    """Return (the words of a command line, whether a > or >> writes to a word a variable or a substitution builds),
    as scan reads them."""
    words, built = scan(command)
    return [word for word in words if isinstance(word, str)], built


def aim(command):
    """Return (whether a remover or a writer in the line may get a file the line names elsewhere, the words the
    others are given themselves).

    It may when one of its words is not a plain literal (a variable, a positional, "$@", a substitution, a glob, {}),
    when it sits in a loop's or a function's body (after do or {), when xargs or find -exec hands it words, with
    `while read`, and with a redirect to a built word. One whose words are all plain literals gets those and nothing
    else, so only they are looked at for it, with the file of each redirect.
    """
    words, built = scan(command)
    loose, own, depth, start = built, [], 0, 0
    for stop in [at for at, word in enumerate(words) if word is END] + [len(words)]:
        part, start = words[start:stop], stop + 1
        fed = any(isinstance(word, str) and word.lower() in FEEDERS for word in part)
        for at, word in enumerate(part):
            rest = [other for other in part[at + 1:] if other is not INTO]
            if word is INTO:
                own += [other for other in rest[:1] if isinstance(other, str)]
            if not isinstance(word, str):
                continue
            depth += 1 if word in ("do", "{") else -1 if word in ("done", "}") and depth else 0
            name = re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")
            loose = loose or name == "while" and rest[:1] == ["read"]
            if name in WRITERS:
                built_word = any(other is TICK or other == "{}" or UNPLAIN.search(other) for other in rest)
                loose = loose or bool(depth) or fed or built_word
                own += [other for other in rest if isinstance(other, str)]
    return loose, own


ESCAPES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
CODED = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|c(.)|(.))", re.S)
NAME = r"(?:[A-Za-z_][A-Za-z_0-9]*(?:\[[^\]{}]*\])?|[0-9]+|[@*])"  # a variable, an array's element, a positional
CODED_WORD = re.compile(r"\$['\"]|\$\{" + NAME + r":?[-=+]")  # a line literal() may read otherwise
DEFAULTED = re.compile(r"\$\{" + NAME + r":?[-=+]")


def ansi(body):
    """Return the text bash makes of the body of a $'...' word: it ends at the first NUL escape, as a C string does."""
    def made(found):
        number = found.group(1) or found.group(2) or found.group(3)
        if number or found.group(4):
            code = int(number, 16) if number else int(found.group(4), 8) % 256
            return chr(code) if 0 < code < 0x110000 else "\0" if code == 0 else ""
        if found.group(5):
            return chr(ord(found.group(5)) & 31)
        return ESCAPES.get(found.group(6), found.group(6) if found.group(6) in "\\'\"?" else found.group(0))
    return CODED.sub(made, body).split("\0")[0]


def literal(command):
    """Return a command line with each word bash would read as plain text written as that text: $'...' (ANSI-C)
    decoded and single-quoted, $"..." as "...", and ${name:-word}, ${name-word}, ${name:=word}, ${name=word},
    ${name:+word} and ${name+word} as word, which is what the word may name. Everything else is left as written."""
    out, index, size, double = [], 0, len(command), False
    while index < size:
        char = command[index]
        found = DEFAULTED.match(command, index) if char == "$" else None
        if char == "\\" and index + 1 < size:
            out.append(command[index:index + 2])
            index += 2
        elif char == "'" and not double:
            end = command.find("'", index + 1)
            end = size - 1 if end < 0 else end
            out.append(command[index:end + 1])
            index = end + 1
        elif found:
            end, depth = found.end(), 1
            while end < size and depth:
                end += 1 if command[end] == "\\" else 0
                depth += {"{": 1, "}": -1}.get(command[end:end + 1], 0)
                end += 1
            out.append(literal(command[found.end():end - 1 if not depth else end]))
            index = end
        elif char == "$" and command[index + 1:index + 2] == "'" and not double:
            end = index + 2
            while end < size and command[end] != "'":
                end += 2 if command[end] == "\\" else 1
            out.append("'" + ansi(command[index + 2:end]).replace("'", "'\\''") + "'")
            index = end + 1
        elif char == "$" and command[index + 1:index + 2] == '"' and not double:
            index += 1
        else:
            double = double != (char == '"')
            out.append(char)
            index += 1
    return "".join(out)


def changes(words, built):
    """Return what in a command line removes or writes files, in words for the refusal, or None: a remover or a
    writer named anywhere, `while read`, or a redirect to a word a variable or a substitution builds."""
    for at, word in enumerate(words):
        name = re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")
        if name in WRITERS:
            return f"{name}, which removes or writes files"
        if name == "while" and words[at + 1:at + 2] == ["read"]:
            return "`while read`, which hands each line it reads to a command"
    return "a redirect (> or >>) to a file a variable or a substitution names" if built else None


def spread(words):
    """Return each word as the shell may hand it on: braces expanded, and the value after an = (of=x, --file=x, f=x)
    beside the whole word; a word a variable or a substitution builds is left out."""
    found = []
    for word in words:
        for made in gate_folders.braces(word):
            found += [made, made.partition("=")[2]] if "=" in made else [made]
    return [word for word in dict.fromkeys(found) if word and not BUILT.search(word)]
