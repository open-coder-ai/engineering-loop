"""Gate: the files a sed script writes and the commands it runs, read from its text."""
import re

SED = frozenset({"sed", "gsed"})
SPACE = re.compile(r"[\s;{}]*")
NUMBER = re.compile(r"\$|\d+(?:~\d+)?|[+~]\d+")
BARE = frozenset("dDpPnNgGhHxz=F")  # commands with no argument
LINE = frozenset("aicrR#:")  # the rest of the line is text, a file read or a label
LABEL = frozenset("btT")


class Unread(Exception):
    """The script could not be followed."""


def scripts(args):
    """Return the script texts a sed command names on its line (-e, --expression, else the first operand)."""
    found, operands, named, index = [], [], False, 0
    while index < len(args):
        word = args[index]
        index += 1
        if word == "--":
            operands += args[index:]
            break
        if word.startswith("--expression"):
            _, joined, value = word.partition("=")
            found += [value] if joined else args[index:index + 1]
            named, index = True, index + (0 if joined else 1)
        elif word == "--file" or word.startswith("--file="):
            named, index = True, index + (1 if word == "--file" else 0)
        elif word.startswith("-") and not word.startswith("--") and len(word) > 1:
            letters = word[1:]
            for at, letter in enumerate(letters):
                if letter in "ef":
                    rest = letters[at + 1:]
                    if letter == "e":
                        found += [rest] if rest else args[index:index + 1]
                    named, index = True, index + (0 if rest else 1)
                    break
                if letter in "il":  # -i takes its suffix joined, -l its width
                    index += 1 if letter == "l" and at + 1 == len(letters) else 0
                    break
        elif not word.startswith("-") or word == "-":
            operands.append(word)
    return found + ([] if named else operands[:1])


def part(text, at, delimiter):
    """Return the index after the next unescaped delimiter from at."""
    while at < len(text):
        if text[at] == "\\":
            at += 2
            continue
        if text[at] == delimiter:
            return at + 1
        at += 1
    raise Unread


def address(text, at):
    """Return the index after one address at `at`, or at when there is none."""
    number = NUMBER.match(text, at)
    if number:
        return number.end()
    if text[at:at + 1] == "/":
        at = part(text, at + 1, "/")
    elif text[at:at + 1] == "\\" and at + 1 < len(text):
        at = part(text, at + 2, text[at + 1])
    else:
        return at
    while text[at:at + 1] in ("I", "M"):
        at += 1
    return at


def rest_of_line(text, at):
    """Return (the text to the end of the line, the index after it)."""
    end = text.find("\n", at)
    end = len(text) if end < 0 else end
    return text[at:end].strip(), end + 1


def follow(text):
    """Return (files written, commands run, whether it runs what it reads) of one script."""
    written, commands, data, at = [], [], False, 0
    while True:
        at = SPACE.match(text, at).end()
        if at >= len(text):
            return written, commands, data
        at = address(text, at)
        if text[at:at + 1] == ",":
            at = address(text, at + 1)
        at = re.compile(r"[\s!]*").match(text, at).end()
        command, at = text[at:at + 1], at + 1
        if command in ("s", "y"):
            delimiter = text[at:at + 1]
            if not delimiter or delimiter in "\\\n":
                raise Unread
            middle = part(text, at + 1, delimiter)
            at = part(text, middle, delimiter)
            replacement = text[middle:at - 1]
            flags = re.compile(r"[gpiImMe\d \t]*").match(text, at)
            at = flags.end()
            if command == "s" and "e" in flags.group(0):
                commands.append(replacement)
                data = True
            if command == "s" and text[at:at + 1] == "w":
                name, at = rest_of_line(text, at + 1)
                written.append(name)
        elif command in ("w", "W"):
            name, at = rest_of_line(text, at)
            written.append(name)
        elif command == "e":
            line, at = rest_of_line(text, at)
            commands += [line] if line else []
            data = data or not line
        elif command in LINE:
            line, at = rest_of_line(text, at)
            while command in "aic" and line.endswith("\\") and at < len(text):
                line, at = rest_of_line(text, at)
        elif command in LABEL:
            end = re.compile(r"[^;\n]*").match(text, at)
            at = end.end()
        elif command in ("q", "Q", "l"):
            at = re.compile(r"[ \t]*\d*").match(text, at).end()
        elif command not in BARE and command != "":
            raise Unread


def acts(args):
    """Return (files written, commands run, whether a script runs what it reads or could not be followed)."""
    written, commands, unread = [], [], False
    for text in scripts(args):
        try:
            files, run, data = follow(text)
        except Unread:
            # not followed: every word after a w is taken as a file it may write
            files, run, data = [line.strip() for line in re.findall(r"[wW]\s*([^\n]+)", text)], [], False
        written += files
        commands += run
        unread = unread or data
    return [name for name in written if name and name not in ("/dev/stdout", "/dev/stderr")], commands, unread
