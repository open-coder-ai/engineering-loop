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


# one command of a script, matched from where the last one ended; a delimiter inside [...] does not close
_BRACKET = r"\[\^?\]?(?:\[[:.=][^\]\n]*\]|[^\]\n])*\]"
_PATTERN = r"(?:(?!(?P=d))" + _BRACKET + r"|\\[\s\S]|(?!(?P=d))[^\\\n\[])*(?P=d)"
_END = r"(?=[ \t\r]*(?:[;\n}#]|\Z))"


def _at(name):
    """Return one address as COMMAND reads it, with its own group name for a delimiter of its own."""
    other = r"\\(?P<" + name + r">[^\\\n])(?:\\.|(?!(?P=" + name + r"))[^\\\n])*(?P=" + name + r")[IM]*"
    plain = r"\d+(?:~\d*)?|\$|[+~]\d*"  # GNU sed takes a bare +N or ~N as an address too
    return r"(?:" + plain + r"|/(?:" + _BRACKET + r"|\\.|[^/\\\n\[])*/[IM]*|" + other + r")"


SKIP = re.compile(r"(?:[ \t\r\n;{}]|#[^\n]*)*")
COMMAND = re.compile(
    r"(?:" + _at("a") + r"(?:[ \t]*,[ \t]*(?:[+~]\d+|" + _at("b") + r"))?)?[ \t!]*"
    r"(?:s(?P<d>[^\\\n])" + _PATTERN + r"(?:\\[\s\S]|(?!(?P=d))[^\\\n])*(?P=d)(?P<flags>[gpiImMe\d]*)"
    r"(?:[wW][ \t]*(?P<also>[^\n]+)|" + _END + r")"
    r"|y(?P<y>[^\\\n])(?:(?:\\[\s\S]|(?!(?P=y))[^\\\n])*(?P=y)){2}" + _END
    + r"|[wW][ \t]*(?P<name>[^\n]+)|e(?P<line>[^\n]*)"
    r"|[aic](?:\\[\s\S]|[^\\\n])*\\?|[rR][^\n]*|[btTv:][ \t]*[^;\s]*|[qQlL][ \t]*\d*" + _END  # a label ends at a blank
    + r"|[=dDgGhHnNpPxzF]" + _END + r"|[{}]|#[^\n]*)")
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


def follow(script):
    """Return (names written, e lines, whether an s runs what it makes, whether all of it was followed) of a script read
    command by command from its start. sed opens a w file before it sees a later fault, so those read so far count."""
    written, lines, runs, at = [], [], False, SKIP.match(script).end()
    while at < len(script):
        found = COMMAND.match(script, at)
        if not found:
            return written, lines, runs, False
        written += [name.strip() for name in (found["name"], found["also"]) if name]
        lines += [] if found["line"] is None else [found["line"].strip()]
        runs = runs or "e" in (found["flags"] or "")
        at = SKIP.match(script, found.end()).end()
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
_PATH = r'[\w./][\w./+-]*'
_USE = r'\$(?:(?P=var)(?!\w)|\{(?P=var)\})'
_VAR = r'(?:' + _USE + r'|"' + _USE + r'")'
_ECHO = r'echo(?: +(?:' + _VAR + r'|"[^"$`\\]*(?:' + _USE + r'[^"$`\\]*)?"|[\w=.-]+))*'
_READ = r'(?:sed -n ' + LINES + r' +' + _VAR + r'|(?:cat|head|tail|wc)(?: +-[a-z]*(?: ?\d+)?)* +' + _VAR \
    + r'|' + _ECHO + r')'
READ_LOOP = re.compile(r'\s*(?:(?P<root>[A-Z])=' + _PATH + r' *[;\n]\s*)?for (?P<var>[a-z_]\w*) in(?: +(?:' + _PATH
                       + r'|(?(root)(?:\$(?P=root)|\$\{(?P=root)\})/[\w./+-]*|(?!))))+ *[;\n]\s*do\s+' + _READ
                       + r'(?: *[;\n]\s*' + _READ + r')* *[;\n]\s*done\s*;?\s*', re.ASCII)
