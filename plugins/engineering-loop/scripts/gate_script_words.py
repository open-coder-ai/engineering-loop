"""Gate: a script's $1..$9 and "$@" read as the words written on the line that starts it or calls its function."""
import re

SAFE = r"[\w./=:@%+,-]+"  # a word bash hands on unchanged, quoted or not: no space, glob, brace, ~ or $
SAFE_WORD = re.compile(SAFE)
USE = re.compile(r"\$(?:([1-9])|\{([1-9])\}|([@*])|\{([@*])\})")
ALL_WORD = re.compile(r"""(?<![^\s;])(")?(?:\$@|\$\{@\}|\$\*|\$\{\*\})(?(1)")(?![^\s;&|)])""")
HEAD = re.compile(r"^[ \t]*(?:function[ \t]+)?([A-Za-z_]\w*)[ \t]*\(\)[ \t]*\{", re.MULTILINE)
# What moves or hides the words: the positionals shifted, the split changed, or text run that is not read here.
MOVES = re.compile(r"\b(?:shift|getopts|eval|IFS|BASH_ARGV|BASH_ARGC|FUNCNAME|command_not_found_handle|trap|source|"
                   r"alias|case|xargs|parallel|find)\b|<<|\\\$|\$\(|`|<\(|>\(|(?:^|[;&|({\n])[ \t]*\.[ \t]|"
                   r"\$\{(?:[1-9@*][^}]|[#!])", re.MULTILINE)
FLAGS_ONLY = re.compile(r"(?:\s*[-+][A-Za-z]*o\s+\w+|\s*[-+][A-Za-z]+)*\s*")  # a set that leaves the words
OPENERS = frozenset(("then", "do", "else", "elif", "if", "while", "until", "time", "!", "{", "(", "command", "exec",
                     "builtin", "coproc"))
PLAIN_COMMAND = re.compile(r"[\w./:+-]+|\[\[?|\}|\)|\{")
ASSIGNED = re.compile(r"""[A-Za-z_]\w*(?:\[\w*\])?\+?=""")
CALLS = 16
WRITTEN = 200_000  # characters of bodies written again at their calls, at most: functions that call each other


def segments(text):
    """Return the simple commands of a text, split at unquoted ; & | and newlines; None when a quote stays open or
    a # outside quotes starts a comment inside a line."""
    found, current, quote, index = [], [], "", 0
    while index < len(text):
        char = text[index]
        if quote:
            quote = "" if char == quote else quote
            if char == "\\" and quote == '"':
                current.append(char)
                index += 1
                char = text[index:index + 1]
        elif char in "\"'":
            quote = char
        elif char == "\\":
            current.append(char)
            index += 1
            char = text[index:index + 1]
        elif char == "#" and (not current or current[-1] in " \t"):
            return None
        elif char in ";&|\n":
            if not (char == "&" and current[-1:] in (["<"], [">"])):
                found.append("".join(current))
                current, char = [], ""
        if char:
            current.append(char)
        index += 1
    return None if quote else [*found, "".join(current)]


def built_command(text):
    """Say whether a command may hand words on unseen: named by anything but a plain word, or a set with words."""
    parts = segments(text)
    if parts is None:
        return True
    for part in parts:
        words = part.split()
        while words and (words[0] in OPENERS or ASSIGNED.match(words[0])):
            if ASSIGNED.match(words[0]) and (words[0].count('"') % 2 or words[0].count("'") % 2):
                return True  # a quoted value with a space: what follows it is not told apart from it here
            words = words[1:]
        if not words or words[0] in ("for", "fi", "done"):
            continue
        if not PLAIN_COMMAND.fullmatch(words[0]) and not HEAD.match(part):
            return True
        if words[0] == "set" and not FLAGS_ONLY.fullmatch(part.partition("set")[2]):
            return True
    return False


def single_quoted_use(text):
    """Say whether a positional stands inside single quotes, where bash leaves it as it is."""
    quote, index = "", 0
    while index < len(text):
        char = text[index]
        if quote == "'":
            if char == "'":
                quote = ""
            elif USE.match(text, index):
                return True
        elif char == "\\":
            index += 1
        elif char in "\"'":
            quote = "" if quote == char else quote or char
        index += 1
    return False


def closing(text, start):
    """Return the index of the } that closes a function body starting at start, quotes skipped; -1 when none."""
    depth, quote, index = 1, "", start
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 1
            elif char == quote:
                quote = ""
        elif char == "\\":
            index += 1
        elif char in "\"'":
            quote = char
        elif char in "{}":
            depth += 1 if char == "{" else -1
            if not depth:
                return index
        index += 1
    return -1


def put(text, words):
    """Return the text with each positional replaced by its word, or None when one has no plain word to take."""
    def joined(found):
        return " ".join(words) if words and all(SAFE_WORD.fullmatch(word) for word in words) else found.group(0)

    def one(found):
        number = found.group(1) or found.group(2)
        word = words[int(number) - 1] if number and int(number) <= len(words) else ""
        if not SAFE_WORD.fullmatch(word):
            raise LookupError(number)
        return word

    try:
        return USE.sub(one, ALL_WORD.sub(joined, text))
    except LookupError:
        return None


def calls(text, name, spans):
    """Return the word lists of every call of a function, or None when its name stands anywhere else."""
    found = []
    call = re.compile(rf"""(?:^|;|&&|\|\||\bthen\b|\bdo\b|\belse\b)[ \t]*$""")
    words = re.compile(rf"""((?:[ \t]+(?:{SAFE}|"{SAFE}"|'{SAFE}'))*)[ \t]*(?=$|;|&&|\|\||\n)""", re.MULTILINE)
    for use in re.finditer(rf"(?<![\w$./-]){name}(?![\w-])", text):
        if any(low <= use.start() < high for low, high in spans):
            if use.start() == spans[0][0]:
                continue
            return None
        line = text[text.rfind("\n", 0, use.start()) + 1:use.start()]
        given = words.match(text, use.end())
        if not call.search(line) or not given:
            return None
        found.append(tuple(word.strip("\"'") for word in given.group(1).split()))
    return list(dict.fromkeys(found))


def functions(text):
    """Return [(name, head start, body start, body end)] for the functions of a text, or None when unsure."""
    found, end = [], 0
    for head in HEAD.finditer(text):
        close = closing(text, head.end())
        if head.start() < end or close < 0:
            return None
        found.append((head.group(1), head.start(), head.end(), close))
        end = close
    return None if len({name for name, *_ in found}) != len(found) else found


def filled(script, args, placed=None):
    """Return a script's text with its positionals read as the words written for them, else the text as it is.

    A function's positionals take the words of each call of it (its body is read once per call); the rest take args,
    the words after the script on the line that runs it (None when the line does not say). Nothing is filled where
    the words could move or be handed on unseen (MOVES, a command named by a variable or in quotes), and a part that
    cannot be filled in full keeps its positionals, which the gate then cannot read, as before.
    """
    text = script.replace("\\\n", " ")
    if not USE.search(text) or MOVES.search(text) or single_quoted_use(text):
        return script
    found = functions(text)
    defined = len(re.findall(r"\(\s*\)", text))  # every f() must be a function read here, and no `function f {`
    keyword = len(re.findall(r"\bfunction\b", text))
    if found is None or built_command(HEAD.sub("", text)) or defined != len(found) or keyword:
        return script
    pieces, at = [], 0
    for name, head, start, end in found:
        top = text[at:head]
        pieces.append((put(top, args) if args else None) or top)
        body = text[start:end]
        span = [(head + text[head:start].find(name), end + 1)]
        given = calls(text, name, span)
        if placed is not None and given:
            placed[name] = body
        copies = [put(body, words) for words in given] if given and len(given) <= CALLS else [None]
        if None in copies or re.search(r"\b(?:cd|pushd|popd)\b", body):
            copies = [body]
        pieces.append(text[head:start] + "\n".join(copies))
        at = end
    rest = text[at:]
    pieces.append((put(rest, args) if args else None) or rest)
    return "".join(pieces)


def at_calls(text, bodies, depth=0, spent=None):
    """Return the text with each function's body, filled, written again after each call of it; LookupError when the
    bodies so written pass WRITTEN characters."""
    spent = [0] if spent is None else spent
    for name, body in bodies.items():
        call = rf"""(?<![\w$./-]){name}(?![\w-])(?![ \t]*\()((?:[ \t]+(?:{SAFE}|"{SAFE}"|'{SAFE}'))*)"""

        def copy(found, body=body):
            words = [word.strip("\"'") for word in found.group(1).split()]
            again = put(body, words) or body
            spent[0] += len(again)
            if spent[0] > WRITTEN:
                raise LookupError(name)
            return found.group(0) + "\n" + (at_calls(again, bodies, depth + 1, spent) if depth < 2 else again) + "\n"
        text = re.sub(call, copy, text)
    return text


def readings(script, args):
    """Return the texts the gate judges for a script: filled where it is defined, and again with each function's body
    at the place of its calls, so that a cd before a call, or in another function, counts. A script whose calls would
    write more than WRITTEN characters is judged as it is, nothing filled."""
    bodies = {}
    text = filled(script, args, bodies)
    try:
        again = at_calls(text, bodies)
    except LookupError:
        return [script]
    return [text] if again == text else [text, again]


def script_args(tokens, program, shell_arguments, shells, line):
    """Return the words a command hands the script it runs, or None when they are not the line's to say (xargs, find
    or parallel add their own)."""
    if re.search(r"\b(?:xargs|parallel|find)\b", line):
        return None
    if program in shells:
        index = shell_arguments(tokens[1:])[0]
        return tokens[index + 2:]
    if tokens[0] in ("source", "."):
        return tokens[2:] or None
    return tokens[1:]
