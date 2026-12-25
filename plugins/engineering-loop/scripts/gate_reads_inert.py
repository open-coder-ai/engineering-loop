"""Gate: whether what a substitution prints stays where nothing can act on it, and whether a sum's names are numbers.

The inner command must only read, and is judged by every rule as if typed alone (gate_unread hands it on), so what
is left to show is where its output goes. It stays put when every command that gets it (as a word, through a variable
or a pipe) is a program that only reads and prints whatever words it is given, and writes it to no file but a plain
data file the line does not name again.
Anything this small grammar does not hold is not shown, and the older rules decide."""
import re
import shlex

from gate_reads import LISTERS, UNSAFE_OPTION, pipeline, reads
from gate_reads_forms import ARITHMETIC

# Programs that only read and print, whatever their words say. Not here: sort and uniq (output files), find (-delete,
# -exec), tree (-o), file (-C), sed and awk (write and run), test and [ (-v evaluates an array subscript).
SINKS = ("echo", "printf", "ls", "cat", "head", "tail", "wc", "grep", "stat", "du", "basename", "dirname", "diff",
         "cut", "tr", "paste", "true")
OPENERS = ("if", "then", "else", "elif", "while", "until", "do", "!", "{")
CLOSERS = ("fi", "done", "}")
SEPARATORS = (";", "&&", "||")
DATA_FILE = re.compile(r"^(?:/tmp/)?(?!/)[\w./-]*\.(?:txt|log|csv|out)$")
NAME = re.compile(r"^([a-z_][a-z0-9_]*)=")
MARK = "__gate_out_{}__"
MARKED = re.compile(r"__gate_out_(\d+)__")
# What can read a name as code or as arithmetic without a $, or hand it to a later command unseen.
EVALUATES = re.compile(r"(?:^|[;&|({\n]|(?<![\w.-])(?:then|do|else|builtin|command)\s)\s*"
                       r"(?:eval|let|declare|typeset|local|"
                       r"export|readonly|unset|set|mapfile|readarray|getopts|coproc|case|select|exec)(?![\w.-])|"
                       r"\[\[|(?<!\$)\(\(\s*[A-Za-z_]|\$\{!|\$\{\w+(?:\[|@|:[^-=?+])")
HEREDOC_OPERATOR = re.compile(r"<<-?[ \t]*(?:'[^']*'|\"[^\"]*\"|\\?[\w.-]+)")
STARTS = re.compile(r"(?:^|[;&|\n({]|(?<![\w.-])(?:do|then|else)\s)\s*$")
# one file's count, or the line numbers of one file: digits and line ends, nothing else
NUMERIC = (re.compile(r"""^\s*wc\s+-[lwc]\s*<\s*(?:"\$\w+"|[\w./-]+)\s*$"""),
           re.compile(r"""^\s*grep\s+-c\s+(?:"(?!-)[^"$`\\]*"|'(?!-)[^']*'|\w[\w.]*)\s+[\w./][\w./-]*\s*$"""),
           re.compile(r"""^\s*grep\s+-n\s+(?:"(?!-)[^"$`\\]*"|'(?!-)[^']*'|\w[\w.]*)\s+"""
                      r"""(?![\w./-]*[*?\[])[\w./][\w./-]*"""
                      r"""\s*\|\s*cut\s+-d:\s+-f1(?:\s*\|\s*(?:head|tail)\s+-(?:n\s*)?1)?\s*$"""))


# what prints names, places and counts, never a file's text
TELLERS = ("ls", "wc", "pwd", "date", "basename", "dirname", "which", "nproc", "whoami", "uname")
FILTERS = ("sort", "uniq", "head", "tail", "cut", "tr", "grep", "paste", "wc")
FIND_ACTS = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls")


def told(words):
    """Say whether a command prints only names, places or counts, and only reads."""
    name, rest = words[0], words[1:]
    if name == "find":
        return not set(rest) & set(FIND_ACTS)
    if name == "ls":
        return True
    if name == "git":
        if rest[:1] != ["ls-files"] and words[:2] not in LISTERS:
            return reads(words) and rest[:1] == ["rev-parse"] or words == ["git", "branch", "--show-current"]
        named = rest[0] == "ls-files" or bool(set(rest) & {"--name-only", "--name-status"})
        return named and not any(word.startswith(UNSAFE_OPTION) for word in rest)
    return name in TELLERS and reads(words)


# a tool saying its version, and a project's tests: what either does is judged as if it were typed alone
VERSIONS = re.compile(r"^\s*(?:(?:python3?|node|npm|java|javac|mvn|ruff|git) (?:--version|-version)|go version)"
                      r"(?: 2>&1)?\s*$")
TEST_RUN = re.compile(r"^\s*(?:python3? -m (?:unittest|pytest)|pytest|go test|npm test|mvn (?:-q )?test)"
                      r"(?: [\w./=-]+)*(?: 2>&1)?(?:\s*\|\s*(?:head|tail)(?: -n)?(?: -?\d+)?)?\s*$")


def printed(inner):
    """Return "names" for a substitution that prints names, counts or a version, "text" for one that only reads or
    runs the tests, else None."""
    if numeric(inner) or VERSIONS.match(inner):
        return "names"
    if TEST_RUN.match(inner):
        return "text"
    commands = pipeline(inner)
    if not commands:
        return None
    filtered = all(command[0] == "paste" or command[0] in FILTERS and reads(command) for command in commands[1:])
    if told(commands[0]) and filtered:
        return "names"
    return "text" if reads(commands[0]) and filtered else None


def numeric(inner):
    """Say whether a substitution can print only digits and line ends."""
    return any(form.match(inner) for form in NUMERIC)


def clouded(inner, text):
    """Say whether a name in a sum is also given what a command prints, where that need not be a number."""
    return any(not numeric(found.group(1))
               for name in set(re.findall(r"(?<![\w$])[A-Za-z_]\w*", inner))
               for found in re.finditer(rf"""(?<![\w$.-]){name}="?(?:\$\((?!\()|`)([^)`]*)""", text))


def number_names(inner, text, before):
    """Say whether every name in a sum holds a number in this line: each way the line binds it gives digits, and one
    of them comes before the sum. Bash evaluates a name's value again inside arithmetic."""
    if not ARITHMETIC.fullmatch(inner) or re.search(r"\d[A-Za-z_]|[<>&|]{3}", inner) or EVALUATES.search(text):
        return False
    return all(bound_to_numbers(name, text, before) for name in set(re.findall(r"(?<![\w$])[A-Za-z_]\w*", inner)))


def bound_to_numbers(name, text, before):
    """Say whether every binding of the name gives digits (a literal, a sum, a count, a for loop's literal list)."""
    if re.search(rf"(?<![\w.-])(?:read|printf\s+-v)\b[^;&|\n]*(?<![\w$]){name}(?!\w)|\b{name}\+=|\$\{{{name}:?=",
                 text):
        return False
    bindings = 0
    for found in re.finditer(rf"(?<![\w$.-]){name}=", text):
        rest = text[found.end():]
        value = re.match(r"(?:\d+|\$\(\([^()]*\)\))(?=[\s;&|)\"]|$)", rest)
        counted = re.match(r"\$\(([^()`$]*(?:\"\$\w+\"[^()`$]*)?)\)(?=[\s;&|]|$)", rest)
        if not value and not (counted and numeric(counted.group(1))):
            return False
        bindings += found.start() < len(before) and bool(STARTS.search(text[:found.start()]))
    for found in re.finditer(rf"(?<![\w.-])for\s+{name}(?!\w)([^;\n]*)", text):
        if not re.fullmatch(r"\s+in(?:\s+\d+)+\s*", found.group(1)):
            return False
        bindings += found.start() < len(before)
    return bindings > 0


def quoting(line, quote):
    """Return (the quote open at the end of the line, where its unquoted << are), else None for a comment."""
    operators, index = [], 0
    while index < len(line):
        char = line[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (not index or line[index - 1] in " \t;&|()<>"):
            return None
        elif line.startswith("<<", index):
            operators.append(index)
            index += 1
        index += 1
    return quote, operators


def marked(text, subs):
    """Return the line as one, with each substitution as a marker word and heredoc bodies taken out, else None.

    What an unquoted body holds (a substitution, a $name) is put after the heredoc operator of its command, as words
    that command is given. A comment, a backslash before a line end and a quote over two lines are not read."""
    for at, sub in sorted(enumerate(subs), key=lambda item: -item[1]["start"]):
        if not sub["body"]:
            text = text[:sub["start"]] + MARK.format(at) + text[sub["end"]:]
    lines, out, index = text.split("\n"), "", 0
    while index < len(lines):
        line = lines[index]
        index += 1
        read = quoting(line, None)
        if read is None or read[0] or line.endswith("\\") or len(read[1]) > 1:
            return None
        if read[1]:
            found = HEREDOC_OPERATOR.match(line, read[1][0])
            if not found:
                return None
            word = re.sub(r"^<<-?[ \t]*", "", found.group(0))
            delimiter, body = word.strip("'\"\\"), []
            tabs = found.group(0).startswith("<<-")
            while index < len(lines) and (lines[index].lstrip("\t") if tabs else lines[index]) != delimiter:
                body.append(lines[index])
                index += 1
            index += 1
            held = [] if word != delimiter else [
                *(MARK.format(at) for at, sub in enumerate(subs)
                  if sub["body"] and any(sub["raw"] in row for row in body)),
                *(name for row in body for name in re.findall(r"\$\{?\w+\}?", row))]
            line = line[:found.start()] + " ".join(["<<", "x", *held]) + line[found.end():]
        joins = line.rstrip().endswith(("|", "&&"))
        out += line + (" " if joins else " ; ")
    return out


def pipelines(line):
    """Return the line's pipelines, each a list of commands (words, redirects), else None for any other grammar."""
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|<>()")
        lexer.whitespace_split, lexer.commenters = True, ""  # a # inside a word is a letter
        tokens = list(lexer)
    except ValueError:
        return None
    found, commands, words, redirects, index = [], [], [], [], 0
    while index <= len(tokens):
        token = tokens[index] if index < len(tokens) else ";"
        index += 1
        if token in SEPARATORS or token == "|":
            if words or redirects:
                commands.append((words, redirects))
            words, redirects = [], []
            if token != "|" and commands:
                found.append(commands)
                commands = []
        elif token in ("<", ">", ">>", "<<", ">&", "&>", "&>>"):
            if index >= len(tokens):
                return None
            if words and words[-1].isdigit():
                words.pop()
            redirects.append((token, tokens[index]))
            index += 1
        elif set(token) <= set(";&|<>()"):
            return None
        elif not words and token in OPENERS:
            continue
        elif not words and token in CLOSERS:  # what a whole loop or group is sent to is not followed
            after = index + 2 if tokens[index:index + 1] == ["<"] else index
            if after < len(tokens) and tokens[after] not in (*SEPARATORS, *CLOSERS):
                return None
            continue
        else:
            words.append(token)
    return found


class Flow:
    """Which names of one line hold a substitution's output, and whether every command that gets it only prints."""

    def __init__(self, line, text, subs):
        """Keep the parsed pipelines, the line as typed and its substitutions."""
        self.line, self.text, self.subs, self.names = line, text, subs, {}

    def held(self, word):
        """Return "" for a word that holds no output, "number" when it can hold only digits, else "any"."""
        kinds = ["number" if numeric(self.subs[int(at)]["raw"]) else "any" for at in MARKED.findall(word)]
        kinds += [kind for name, kind in self.names.items() if re.search(rf"\$\{{?{name}(?!\w)", word)]
        return "any" if "any" in kinds else kinds[0] if kinds else ""

    def taint(self, name, words):
        """Note that a name holds what these words hold; say whether that changed."""
        kinds = [kind for kind in map(self.held, words) if kind]
        if not kinds:
            return False
        kind = "any" if "any" in kinds or self.names.get(name) == "any" else "number"
        changed = self.names.get(name) != kind
        self.names[name] = kind
        return changed

    def spread(self):
        """Follow the output through assignments and for lists until no name changes."""
        changed = True
        while changed:
            changed = False
            for words, _ in (command for commands in self.line for command in commands):
                if words and all(NAME.match(word) for word in words):
                    for word in words:
                        changed |= self.taint(NAME.match(word).group(1), [word])
                elif words[:1] == ["for"] and words[2:3] == ["in"]:
                    changed |= self.taint(words[1], words[3:])

    def quiet(self, words):
        """Say whether a command only prints, whatever output its words hold."""
        program = words[0]
        if program == "printf":
            form = words[1] if len(words) > 1 else ""
            return not (form.startswith("-") or "%n" in form or self.held(form))
        if program == "sed":  # line numbers only, and only to print: sed -n N,Mp FILE
            return words[1:2] == ["-n"] and len(words) == 4 and self.held(words[2]) != "any" and bool(
                re.fullmatch(r"(?:\d|\$\w+|\$\{\w+\}|__gate_out_\d+__|,)+p", words[2])) and not self.held(words[3])
        if program == "git":  # git grep reads its pattern after -e, whatever it holds, when it is one quoted word
            after = [at for at, word in enumerate(words) if self.held(word)]
            quoted = re.findall(r"""-e\s+"\$\{?\w+\}?"(?=[\s;&|]|$)""", self.text)
            return words[1:2] == ["grep"] and (not after or len(quoted) == len(re.findall(r"-e\s", self.text))) and all(
                words[at - 1] == "-e" and re.fullmatch(r"\$\{?\w+\}?", words[at]) for at in after)
        if program in ("echo", "printf") and any(  # a file's text is a whole argument of these, or none
                self.printed_text(word) for word in words):
            return False
        return program in SINKS

    def printed_text(self, word):
        """Say whether a word holds part of it, and not all of it, from a substitution that prints a file's text."""
        return not MARKED.fullmatch(word) and any(
            printed(self.subs[int(at)]["raw"]) == "text" for at in MARKED.findall(word))

    def writes(self, redirects):
        """Say whether the output, redirected, lands only in data files the line names nowhere else."""
        for operator, target in redirects:
            if self.held(target) and operator != "<<":
                return False
            if operator in ("<", "<<") or operator == ">&" and target in ("1", "2"):
                continue
            if not DATA_FILE.match(target) or ".." in target or self.text.count(target.rpartition("/")[2]) != 1:
                return False
        return True

    def stays(self):
        """Say whether every command that gets the output, and every command it is piped into, only prints."""
        self.spread()
        if any(not re.fullmatch(r"[a-z_][a-z0-9_]*", name) or name.endswith("proxy") or name.startswith("npm_")
               or name in ZSH_PATHS
               for name in self.names):  # a name the environment may already hand to every program
            return False
        for commands in self.line:
            piped = False
            for words, redirects in commands:
                listed = words[:1] == ["for"] and all(
                    printed(self.subs[int(at)]["raw"]) == "names" for word in words for at in MARKED.findall(word))
                assigns = words and (all(NAME.match(word) for word in words) or listed)
                gets = piped or any(self.held(word) for word in words) or any(
                    self.held(target) for _, target in redirects)
                if gets and assigns and (redirects or len(commands) > 1):
                    return False
                if words[:1] != ["diff"] and any(self.subs[int(at)]["kind"] == "<("  # only diff reads one for us
                                                 for word in words for at in MARKED.findall(word)):
                    return False
                if gets and not assigns:
                    if not words or not self.quiet(words) or not self.writes(redirects):
                        return False
                    piped = True
        for sub in self.subs:  # a substitution that reads a held name must itself only print
            if sub["kind"] != "$((" and any(re.search(rf"\$\{{?{name}(?!\w)", sub["raw"]) for name in self.names):
                inner = pipelines(sub["raw"])
                if inner is None or not all(words and words[0] in SINKS for c in inner for words, _ in c):
                    return False
        return True


# What a line with a doubted substitution may not hold: each runs or evaluates a text this grammar does not follow.
UNFOLLOWED = re.compile(r"\$'|\$\[|\$_(?!\w)|\$\{(?![A-Za-z_]\w*\})")
ZSH_PATHS = ("path", "cdpath", "fpath", "manpath")  # lower-case names a shell ties to where it looks for programs


def runs_a_word(found):
    """Say whether a command of the line takes its program from a variable."""
    for words, _ in (command for commands in found for command in commands):
        program = next((word for word in words if not NAME.match(word)), "")
        if "$" in program:
            return True
    return False


def stays_put(text, subs):
    """Say whether every command substitution's output in the line reaches only commands that read and print."""
    unread = any(sub["kind"] == ">(" or printed(sub["raw"]) is None for sub in subs)
    if unread or UNFOLLOWED.search(text) or EVALUATES.search(text):
        return False
    line = marked(text, subs)
    found = None if line is None else pipelines(line)
    if found is None or runs_a_word(found):
        return False
    marks = sum(len(MARKED.findall(word)) for commands in found for words, redirects in commands
                for word in [*words, *(target for _, target in redirects)])
    if marks < len(subs):
        return False
    return Flow(found, text, subs).stays()
