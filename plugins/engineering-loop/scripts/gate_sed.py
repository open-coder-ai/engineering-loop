"""Gate: the one sed shape that only reads (a line-range print), and the one for loop that does."""
import re

QUIET = ("-n", "--quiet", "--silent", "-E", "-nE", "-En")  # quiet, or extended regular expressions
LINES = r"(?:\d+|\$)(?:,(?:\d+|\$))?p"  # 1,40p  5p  10,$p  $p: a line range printed
_ADDRESS = r"(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)"  # a line number, the last line, or a /regex/ closed by its first slash
PRINT = re.compile(_ADDRESS + r"(?:," + _ADDRESS + r")?p")  # those lines printed, nothing else
# a script that may write or run something: a w, W or e command, or the w or e flag of s
ACTS = re.compile(r"(?:^|[;{}\n\d$/])\s*[wWe](?:\s|$)|/[gpiImM\d]*[we](?:\s|$)")


def prints_only(args):
    """Say whether a sed command only prints a range: only -n, --quiet or --silent as options, one script of the form
    A,Bp, each address a line number, $ or /regex/ (no w, e, r, s or y command, no -i, -f, -e, -s or combined
    flags), then the files it reads."""
    words = list(args)
    while words and words[0] in QUIET:
        words.pop(0)
    return len(words) >= 1 and bool(PRINT.fullmatch(words[0])) and not any(
        word.startswith("-") and word != "-" for word in words[1:])


# a w or W command or flag and the file it names; an e command, after its address, and its line; the e flag of s
WRITES = re.compile(r"(?<![A-Za-z])[gpiImMe\d]*[wW](?=\s|[./~])(?P<name>[^\n]*)")
RUNS = re.compile(r"(?:^|[;{}\n])\s*(?:" + _ADDRESS + r"(?:," + _ADDRESS + r")?)?[\s!]*e(?![\w/])(?P<line>[^\n]*)")
FLAGGED = re.compile(r"s([^\\\n\s\w])(?:\\.|(?!\1)[^\\\n])*\1(?:\\.|(?!\1)[^\\\n])*\1[gpiImMw\d]*e")


def acts(args):
    """Return (files a sed script writes, commands its e lines run, whether it runs what it reads), from its text."""
    import gate_programtext  # here: it imports the modules that import this one
    texts = gate_programtext.program_text("sed", args)
    written = [found["name"].strip() for text in texts for found in WRITES.finditer(text)]
    lines = [found["line"].strip() for text in texts for found in RUNS.finditer(text)]
    unread = "" in lines or any(FLAGGED.search(text) for text in texts)
    return [name for name in written if name and not name.startswith("/dev/std")], [x for x in lines if x], unread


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
    return any(not name or not re.search(rf"(?:^|[;&\n])\s*{name}=[\w./+:-]+\s*(?=[;&\n])", source) for name in used)


def shell_words(source):
    """Return (word, live) for each word of a command text, `live` when a $ of it is one the shell may expand: any
    unquoted one, or one in double quotes before something other than /, a quote, a blank or the closing quote.
    None when the quoting cannot be told for certain (a heredoc, a comment, $'...', an open quote)."""
    if "<<" in source:
        return None
    found, word, live, quote, index = [], None, False, None, 0
    while index < len(source):
        char, following = source[index], source[index + 1:index + 2]
        if quote == "'":
            if char == "'":
                quote = None
            else:
                word += char
        elif char == "\\":
            if following != "\n":
                word = (word or "") + ("" if not quote or following in '$`"\\' else char) + following
            index += 1
        elif quote == '"':
            if char == '"':
                quote = None
            else:
                live = live or char == "$" and following not in ('', '/', '"', "'", " ", "\t")
                word += char
        elif char in "'\"":
            quote, word = char, word or ""
        elif char in " \t\n;&|<>()":
            if word is not None:
                found.append((word, live))
            word, live = None, False
        elif char == "#" and word is None or char == "$" and following == "'":
            return None
        else:
            live = live or char == "$"
            word = (word or "") + char
        index += 1
    if quote:
        return None
    return found + ([(word, live)] if word is not None else [])


def literal_dollars(args, source):
    """Return sed's words with each $ of a script that the shell cannot expand written as %, so the script is not
    taken for a path built from a variable; every other word, and a script that may write or run, is left as it is."""
    words = shell_words(source)
    if words is None:
        return list(args)
    import gate_programtext  # here: it imports the modules that import this one
    scripts = gate_programtext.program_text("sed", args)

    def literal(word):
        """Say whether every place the text holds this word keeps its $ from the shell."""
        lives = [live for found, live in words if found == word]
        return word in scripts and "$" in word and bool(lives) and not any(lives) and not ACTS.search(word)

    return [word.replace("$", "%") if literal(word) else word for word in args]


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
