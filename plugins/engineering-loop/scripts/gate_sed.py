"""Gate: the one sed shape that only reads (a line-range print), and the one for loop that does."""
import re

QUIET = ("-n", "--quiet", "--silent", "-E", "-nE", "-En")  # quiet, or extended regular expressions
LINES = r"(?:\d+|\$)(?:,(?:\d+|\$))?p"  # 1,40p  5p  10,$p  $p: a line range printed
_ADDRESS = r"(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)"  # a line number, the last line, or a /regex/ closed by its first slash
PRINT = re.compile(_ADDRESS + r"(?:," + _ADDRESS + r")?p")  # those lines printed, nothing else


def prints_only(args):
    """Say whether a sed command only prints a range: only -n, --quiet or --silent as options, one script of the form
    A,Bp, each address a line number, $ or /regex/ (no w, e, r, s or y command, no -i, -f, -e, -s or combined
    flags), then the files it reads."""
    words = list(args)
    while words and words[0] in QUIET:
        words.pop(0)
    return len(words) >= 1 and bool(PRINT.fullmatch(words[0])) and not any(
        word.startswith("-") and word != "-" for word in words[1:])


# the single tokens of a script; its parts are read by hand, forward only, so no script takes more than its length
SKIP = re.compile(r"(?:[ \t\r\n;{}]|#[^\n]*)*")
NUMBER = re.compile(r"\d+(?:~\d*)?|\$|[+~]\d*")  # GNU sed takes a bare +N or ~N as an address too
COMMA = re.compile(r"[ \t]*,[ \t]*")
MARKS = re.compile(r"[ \t!]*")
NESTED = re.compile(r"\[[:.=][^\]\n]*\]")
END = re.compile(r"[ \t\r]*(?:[;\n}#]|\Z)")
REST = re.compile(r"[^\n]*")
FLAGS = re.compile(r"[gpiImMe\d]*")
TEXT = re.compile(r"(?:\\[\s\S]|[^\\\n])*\\?")
LABEL = re.compile(r"[ \t]*[^;\s]*")  # a label ends at a blank
COUNT = re.compile(r"[ \t]*\d*")
MODIFIERS = re.compile(r"[IM]*")
# where a script cannot be followed, these three say whether it may write or run something
WRITES = re.compile(r"(?<![A-Za-z\d])[gpiImMe\d]*[wW](?=\s|[./~])(?P<name>[^\n]*)")
RUNS = re.compile(r"(?:^|[;{}\n])[ \t!]*(?:" + _ADDRESS + r"(?:," + _ADDRESS + r")?[ \t!]*)?e(?![\w/])(?P<line>[^\n]*)")
FLAGGED = re.compile(r"s([^\\\n\s\w])(?:\\.|(?!\1)[^\\\n])*\1(?:\\.|(?!\1)[^\\\n])*\1[gpiImMw\d]*e")
LONGEST = 4000  # a longer script is not followed: the patterns here must end well inside the hook's time limit
# a quoted span; a double quote nothing closes runs to the end, so no later quote scans the same text again
SPANS = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*(")|"(?:\\.|[^"\\])*\\?\Z""", re.DOTALL)


def script_texts(args):
    """Return sed's script texts, or None when together they are longer than the gate follows."""
    import gate_programtext  # here: it imports the modules that import this one
    texts = gate_programtext.program_text("sed", args)
    return None if sum(len(word) for word in args if word in texts) > LONGEST else texts  # texts holds pieces too


def scripts(args):
    """Return sed's scripts in the order it joins them: every -e, else the first operand; -f names a file instead."""
    found, operands, named, words = [], [], False, iter(args)
    for word in words:
        if word == "--":
            operands += words
        elif word.startswith("--"):
            name, given, value = word.partition("=")
            if name in ("--expression", "--file", "--line-length"):
                value = value if given else next(words, "")
                found += [value] if name == "--expression" else []
                named = named or name != "--line-length"
        elif re.match(r"\d*[<>]", word):  # a redirection, and its target when that is the next word
            if re.fullmatch(r"\d*[<>]+&?", word):
                next(words, "")
        elif word.startswith("-") and word != "-":
            flag = re.search(r"[efil]", word)
            if flag and flag[0] != "i":  # what follows -i is its suffix
                value = word[flag.end():] or next(words, "")
                found += [value] if flag[0] == "e" else []
                named = named or flag[0] != "l"
        else:
            operands.append(word)
    return found if named else operands[:1]


def bracket(script, at):
    """Return where the [...] opening at `at` ends, or -1: a ] written first, and a [:name:] inside, do not end it."""
    at += 2 if script.startswith("^", at + 1) else 1
    first = at + 1 if script.startswith("]", at) else -1
    at, nested, open_nest = max(at, first), -1, True
    while at < len(script) and script[at] not in "]\n":
        found = NESTED.match(script, at) if open_nest and script[at] == "[" else None
        if found:
            at = nested = found.end()
            continue
        if script[at] == "[" and script[at + 1:at + 2] in (":", ".", "="):
            open_nest = False  # no ] is left on this line, so no later one is looked for
        at += 1
    if script.startswith("]", at):
        return at + 1
    return nested if nested >= 0 else first  # else the ] already passed is the one that closes it


def part(script, at, delimiter, brackets=False, over_lines=True):
    """Return where the part that `delimiter` closes ends, or -1 where nothing closes it."""
    while 0 <= at < len(script):
        char = script[at]
        if char == delimiter:
            return at + 1
        if char == "\\":
            if at + 1 >= len(script) or script[at + 1] == "\n" and not over_lines:
                return -1
            at += 2
        elif char == "\n":
            return -1
        else:
            at = bracket(script, at) if char == "[" and brackets else at + 1
    return -1


def address(script, at):
    """Return where the one address starting at `at` ends, or -1 where none does."""
    found = NUMBER.match(script, at)
    if found:
        return found.end()
    opening, delimiter = script[at:at + 1], script[at + 1:at + 2]
    if opening == "/":
        end = part(script, at + 1, "/", brackets=True, over_lines=False)
    elif opening == "\\" and delimiter not in ("", "\\", "\n"):
        end = part(script, at + 2, delimiter, over_lines=False)
    else:
        return -1
    return MODIFIERS.match(script, end).end() if end >= 0 else -1


def command(script, at):
    """Return (end, file it writes, e line, whether an s runs what it makes) of the command at `at`, or None."""
    after = address(script, at)
    if after >= 0:
        comma = COMMA.match(script, after)
        second = address(script, comma.end()) if comma else -1
        at = second if second >= 0 else after
    at = MARKS.match(script, at).end()
    char, at = script[at:at + 1], at + 1
    if char in ("s", "y"):
        delimiter = script[at:at + 1]
        if delimiter in ("", "\\", "\n"):
            return None
        end = part(script, part(script, at + 1, delimiter, brackets=char == "s"), delimiter)
        if end < 0:
            return None
        flags = FLAGS.match(script, end)[0] if char == "s" else ""
        end += len(flags)
        if char == "s" and script[end:end + 1] in ("w", "W"):
            name = REST.match(script, end + 1)
            return (name.end(), name[0], None, "e" in flags) if name[0] else None
        return (end, None, None, "e" in flags) if END.match(script, end) else None
    if char in ("w", "W", "e", "r", "R", "#"):
        rest = REST.match(script, at)
        if char in ("w", "W"):
            return (rest.end(), rest[0], None, False) if rest[0] else None
        return rest.end(), None, rest[0] if char == "e" else None, False
    if char in ("a", "i", "c"):
        return TEXT.match(script, at).end(), None, None, False
    if char in ("b", "t", "T", "v", ":"):
        return LABEL.match(script, at).end(), None, None, False
    if char in ("q", "Q", "l", "L"):
        at = COUNT.match(script, at).end()
    elif char not in ("=", "d", "D", "g", "G", "h", "H", "n", "N", "p", "P", "x", "z", "F"):
        return (at, None, None, False) if char in ("{", "}") else None
    return (at, None, None, False) if END.match(script, at) else None


def follow(script):
    """Return (names written, e lines, whether an s runs what it makes, whether all of it was followed) of a script read
    command by command from its start. sed opens a w file before it sees a later fault, so those read so far count."""
    written, lines, runs, at = [], [], False, SKIP.match(script).end()
    while at < len(script):
        found = command(script, at)
        if not found:
            return written, lines, runs, False
        end, name, line, flagged = found
        written += [name.strip()] if name else []
        lines += [] if line is None else [line.strip()]
        runs = runs or flagged
        at = SKIP.match(script, end).end()
    return written, lines, runs, True


def acts(args):
    """Return (files a sed script writes, commands its e lines run, whether it runs what it reads), from its text."""
    texts = script_texts(args)
    script = "\n".join(scripts(args))
    if texts is None or len(script) > LONGEST:
        return [], [], True
    written, lines, runs, followed = follow(script)
    if not followed:  # the names the patterns see are judged too, so the refusal can say which file
        written += [found["name"].strip() for text in texts for found in WRITES.finditer(text)]
        runs = runs or any(pattern.search(text) for pattern in (WRITES, RUNS, FLAGGED) for text in texts)
    written = [name for name in written if name and not name.startswith("/dev/std")]
    return written, [line for line in lines if line], runs or "" in lines


def unread_operand(args, source):
    """Say whether a print by /regex/ address reads a file named by a variable this line does not set to written-out
    words: what such a word holds is not known, an option or a second script among the things it can be."""
    words = list(args)
    while words and words[0] in QUIET:
        words.pop(0)
    if not words or "/" not in words[0]:
        return False
    used = {name for word in words[1:] if "$" in word or "`" in word
            for name in re.findall(r"\$\{?(\w*)", word) or [""]}
    pieces = re.split(r"[;&\n]", source)[:-1]  # read once, however many names the words use
    plain = {found[1] for found in (re.fullmatch(r"(\w+)=[\w./+:-]+", piece.strip()) for piece in pieces) if found}
    return not used <= plain


def literal_dollars(args, source):
    """Return sed's words with each $ of a single-quoted script written as %, so the script is not taken for a path
    built from a variable: a script every mention of which in the line is one whole single-quoted word."""
    scripts = script_texts(args) or ()
    single = SPANS.sub(lambda found: '""' if found[1] else found[0], source)  # what double quotes hold is the shell's

    def literal(word):
        """Say whether the shell can expand nothing in any mention of this script."""
        quoted = re.findall(rf"(?<![^\s;&|(])'{re.escape(word)}'(?![^\s;&|)])", single)
        return word in scripts and "$" in word and "'" not in word and len(quoted) == source.count(word) > 0

    taken = {word for word in set(args) if literal(word)}
    return [word.replace("$", "%") if word in taken else word for word in args]


# A whole command line that is one loop over written-out files (under a one-letter root set in the same line, if any)
# whose every command reads: sed -n N,Mp, cat, head, tail, wc or echo, of the loop's own variable. No glob, other
# variable, redirect, pipe or command beside it, so no file word holds a blank or a glob and a bare $f is that word.
_PATH = r'(?:[A-Za-z]:(?=/))?[\w./][\w./+-]*'  # Windows: a drive letter's colon, and no other
_USE = r'\$(?:(?P=var)(?!\w)|\{(?P=var)\})'
_VAR = r'(?:' + _USE + r'|"' + _USE + r'")'
_ECHO = r'echo(?: +(?:' + _VAR + r'|"[^"$`\\]*(?:' + _USE + r'[^"$`\\]*)?"|[\w=.-]+))*'
_READ = r'(?:sed -n ' + LINES + r' +' + _VAR + r'|(?:cat|head|tail|wc)(?: +-[a-z]*(?: ?\d+)?)* +' + _VAR \
    + r'|' + _ECHO + r')'
READ_LOOP = re.compile(r'\s*(?:(?P<root>[A-Z])=' + _PATH + r' *[;\n]\s*)?for (?P<var>[a-z_]\w*) in(?: +(?:' + _PATH
                       + r'|(?(root)(?:\$(?P=root)|\$\{(?P=root)\})/[\w./+-]*|(?!))))+ *[;\n]\s*do\s+' + _READ
                       + r'(?: *[;\n]\s*' + _READ + r')* *[;\n]\s*done\s*;?\s*', re.ASCII)
