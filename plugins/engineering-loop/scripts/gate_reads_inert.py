"""Gate: the one plain shape in which a substitution the other rules do not read is let through.

A list of what may stand in the whole line, not of what may not: commands from a short list that only read and print,
a variable given what such a command prints, and those joined by ; && a line end or a pipe, with a redirect into a
plain data file. Every character is taken by this grammar or the line is not of the shape, and the older rules then
refuse it."""
import re

# Programs that only read and print, each written as a bare word.
PROGRAMS = ("cat", "echo", "printf", "head", "tail", "wc", "ls", "grep", "sort", "uniq", "basename", "dirname", "test",
            "[")
# Lower-case names a shell or a program reads: a line may not give one of them what a command prints.
READ_NAMES = re.compile(r"(?:path|cdpath|fpath|manpath|module_path|mailpath|argv|fignore|histchars|prompt\d?|psvar|"
                        r"status|ifs|auto_resume|npm_\w*|\w*proxy)$")
ASSIGN = re.compile(r"([a-z][a-z0-9_]*)=")
USE = re.compile(r"\$[A-Za-z][A-Za-z0-9_]*(?![A-Za-z0-9_\[])")  # $name, never a subscript after it
BARE = re.compile(r"[A-Za-z0-9_./:@%+,=*?~-]")
TARGET = re.compile(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:txt|log|csv|out)$")
NAMING = ("ls", "wc", "basename", "dirname")  # print names and counts, never a file's text
SIGNS = ("=", "!=", "==")
UNARY = ("-z", "-n", "-f", "-d", "-e", "-s", "-r")
MOST_DEEP = 4


class Other(Exception):
    """The line holds something the shape does not."""


class Word:
    """One word: its plain text, and whether it holds a value only the shell knows, outside quotes or in them."""

    def __init__(self):
        """Start empty."""
        self.text, self.bare, self.quoted, self.marked = "", False, False, False
        self.printed, self.parts = [], 0  # the programs of its substitutions, and how many pieces it is made of

    def known(self):
        """Say whether the word is what it reads as: no value, no glob."""
        return not (self.bare or self.quoted or set("*?~") & set(self.text) and not self.marked)


def clouded(inner, text):
    """Say whether a name in a sum is also given what a command prints: the shell evaluates that as arithmetic."""
    return any(re.search(rf"""(?<![\w$.-]){name}="?(?:\$\((?!\()|`)""", text)
               for name in set(re.findall(r"(?<![\w$])[A-Za-z_]\w*", inner)))


def plain_line(text):
    """Return how many substitutions of the line are its own when the whole line has the shape, else None."""
    try:
        return Reader(text, 0).line()
    except Other:
        return None


class Reader:
    """A cut of one line, character by character."""

    def __init__(self, text, depth):
        """Keep the text and where the cut stands."""
        self.text, self.at, self.depth, self.found = text, 0, depth, 0

    def peek(self, sign):
        """Say whether the text goes on with this."""
        return self.text.startswith(sign, self.at)

    def take(self, sign):
        """Step over this when it is next."""
        if self.peek(sign):
            self.at += len(sign)
            return True
        return False

    def blanks(self):
        """Step over spaces and tabs."""
        while self.take(" ") or self.take("\t"):
            pass

    def line(self, closing=False):
        """Cut the commands of a line, or of a substitution up to its closing paren; return the substitutions met."""
        piped = False
        while True:
            self.blanks()
            while self.take("\n"):
                self.blanks()
            if self.at >= len(self.text) or closing and self.peek(")"):
                if piped or closing and self.at >= len(self.text):
                    raise Other
                return self.found
            assigned = self.command(piped)
            self.blanks()
            piped = self.peek("|") and not self.peek("||") and not self.peek("|&")
            if piped:
                if assigned:
                    raise Other
                self.at += 1
            elif not (self.at >= len(self.text) or closing and self.peek(")")):
                if closing or not (self.take("&&") or self.take(";") or self.take("\n")):
                    raise Other  # inside $( ) there is one command or one pipe

    def command(self, piped):
        """Cut one command: a name given a substitution, or a listed program with its words; return whether it was a
        name's."""
        name = ASSIGN.match(self.text, self.at)
        if name:
            if piped or READ_NAMES.match(name.group(1)):
                raise Other
            self.at = name.end()
            quoted = self.take('"')
            if not self.peek("$("):
                raise Other
            self.substitution()
            if quoted and not self.take('"'):
                raise Other
            if self.at < len(self.text) and self.text[self.at] not in " \t\n;&|)":
                raise Other
            return True
        words = []
        while True:
            self.blanks()
            if self.at >= len(self.text) or self.text[self.at] in "\n;&|)":
                break
            if self.peek(">"):
                if not words:
                    raise Other
                self.redirect()
                continue
            words.append(self.word())
        self.program(words)
        return False

    def redirect(self):
        """Cut > or >> and its plain data file."""
        if not self.take(">>"):
            self.take(">")
        self.blanks()
        target = self.word()
        plain = target.known() and not target.marked and TARGET.match(target.text)
        if not plain or "hooks" in target.text.split("/"):
            raise Other

    def word(self):
        """Cut one word."""
        word = Word()
        start = self.at
        while self.at < len(self.text) and self.text[self.at] not in " \t\n;&|)<>":
            char = self.text[self.at]
            if char == "'":
                end = self.text.find("'", self.at + 1)
                if end < 0 or "\n" in self.text[self.at:end]:
                    raise Other
                word.text, word.marked, word.parts = word.text + self.text[self.at + 1:end], True, word.parts + 1
                self.at = end + 1
            elif char == '"':
                self.double(word)
            elif char == "$":
                self.value(word)
                word.bare = True
            elif BARE.match(char) or char in "[]" and self.at == start and self.alone(self.at + 1):
                word.text, word.parts = word.text + char, word.parts + 1
                self.at += 1
            else:
                raise Other
        if self.peek(">") and word.text.isdigit() and not word.marked:  # 2> is the shell's, not a word
            raise Other
        if self.at == start:
            raise Other
        return word

    def alone(self, after):
        """Say whether a word ends here."""
        return after >= len(self.text) or self.text[after] in " \t\n;&|)"

    def double(self, word):
        """Cut a double-quoted part."""
        self.at += 1
        word.marked = True
        while not self.take('"'):
            if self.at >= len(self.text) or self.text[self.at] in "\\`\n":
                raise Other
            if self.text[self.at] == "$":
                self.value(word)
                word.quoted = True
            else:
                word.text, word.parts = word.text + self.text[self.at], word.parts + 1
                self.at += 1

    def value(self, word):
        """Cut $name or $( line ) into a word."""
        word.parts += 1
        if self.peek("$("):
            word.printed.append(self.substitution())
            return
        found = USE.match(self.text, self.at)
        if not found:
            raise Other
        self.at = found.end()

    def substitution(self):
        """Cut $( line ): the line inside has the same shape."""
        if self.peek("$((") or self.depth >= MOST_DEEP:
            raise Other
        inner = Reader(self.text, self.depth + 1)
        inner.at = self.at + 2
        inner.blanks()
        first = inner.text[inner.at:].split(None, 1)[0].rstrip(")") if inner.text[inner.at:].strip() else ""
        inner.line(closing=True)
        if not inner.take(")"):
            raise Other
        self.at = inner.at
        self.found += 1
        return first

    def program(self, words):
        """Hold a command's words to what its program may be given."""
        if not words or words[0].marked or words[0].bare or words[0].text not in PROGRAMS:
            raise Other
        name, args = words[0].text, words[1:]
        if name in ("echo", "printf") and any(  # a file's text is a whole argument of these, or none of it
                word.parts > 1 and set(word.printed) - set(NAMING) for word in args):
            raise Other
        if name in ("sort", "uniq"):  # both write a file named to them: every word is read as it is
            if not all(word.known() for word in args):
                raise Other
            if any(word.text.startswith("--") or word.text[:1] == "-" and "o" in word.text for word in args):
                raise Other
            if name == "uniq" and len([word for word in args if word.text == "-" or word.text[:1] != "-"]) > 1:
                raise Other
        elif name == "printf":  # a literal format of text only: no -v, no number (a shell may evaluate one)
            if not args or not args[0].known() or args[0].text.startswith("-") or \
                    re.search(r"%(?![s%])", args[0].text):
                raise Other
        elif name in ("test", "["):
            self.tests(name, args)

    def tests(self, name, args):
        """Hold test and [ to one string or file test, each value in quotes."""
        if name == "[":
            if not args or args[-1].text != "]" or not args[-1].known():
                raise Other
            args = args[:-1]
        if any(word.bare for word in args):
            raise Other
        unary = len(args) == 2 and args[0].known() and args[0].text in UNARY
        binary = len(args) == 3 and args[1].known() and args[1].text in SIGNS
        if not (unary or binary):
            raise Other
