"""Gate: the words of sed, awk and grep that are program text or a pattern, not paths (RUN3-GATE b)."""
import re

from gate_layout2_base import quoted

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


def data_reaching(word, folder, wanted, contains, names_of):
    """Return the word (as a list) when program text names a wanted place: it holds one of `contains`, or a part of it
    split at spaces resolves to a wanted path. A part with a glob (the `.*` of a regex) is not matched on disk and a
    lone slash (awk -F/) is no folder; a path the text spells (`w /a/b`) is still judged. names_of resolves a word."""
    if any(place in word for place in contains):
        return [word]
    parts = [part for part in word.split() if not re.search(r"[*?\[]", part) and not re.fullmatch(r"[/\\]+", part)]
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
