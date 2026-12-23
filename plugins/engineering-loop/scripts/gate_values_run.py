"""Gate: write out the commands gate_values_line split, in the order bash runs them, with the values it can settle."""
import re

from gate_values_line import ASSIGNMENT, LIMIT, NAME, PROGRAM, SETTLED, UNREAD, Unread

# Names bash gives a value of its own, or that change how a later word or command is read.
SPECIAL = re.compile(r"(?:IFS|PATH|HOME|ENV|CDPATH|SHELLOPTS|GLOBIGNORE|POSIXLY_CORRECT|PROMPT_COMMAND|PS4|PWD|"
                     r"OLDPWD|RANDOM|SRANDOM|SECONDS|LINENO|UID|EUID|PPID|GROUPS|DIRSTACK|HISTCMD|HOSTNAME|OPTIND|"
                     r"OPTARG|REPLY|PIPESTATUS|FUNCNAME|_|BASH\w*|EPOCH\w*|GIT_\w*)\Z")
FLAGS = re.compile(r"-[euxo]+\Z|pipefail\Z|errexit\Z|nounset\Z")  # the words of a set that leaves the positionals
CALLS = 16


def may_be_v(shown, value):
    """Say whether a word of printf or test may be -v, which sets or evaluates a name, however it is written."""
    bare = re.sub(r"""[\\'"]""", "", shown)
    return bare.startswith(("-v", "$")) or bare.startswith("-") and any(mark in bare for mark in "{*?[$")


def program_of(words):
    """Return the unquoted text of a command's first word, "" when it starts with a redirection."""
    first = words[0] if words else ("redirect",)
    return "".join(part for kind, part in first[1] if kind == "text") if first[0] == "word" else ""


class Run:
    """The commands written out in the order bash runs them."""

    def __init__(self, line):
        """Keep the line and start with nothing settled."""
        self.line, self.values, self.out, self.calls, self.size = line, {}, [], 0, 0
        self.defined, self.called = set(), set()
        self.assigned, self.open = set(), set()  # open: names used where nothing settles them
        self.derived = set()  # names whose value the gate cannot read itself: built from a variable or an argument

    def filled(self, parts, params):
        """Return (the word as written out, its value or None when the line does not settle it)."""
        shown, value = "", ""
        for kind, part in parts:
            if kind == "use":
                name = part
                if name.isdigit():
                    if params is None or int(name) > len(params):
                        raise Unread
                    known = params[int(name) - 1]
                else:
                    known = self.values.get(name)
                    if known is None:
                        self.open.add(name)
                unread = name.isdigit() or name in self.derived
                shown += known if known is not None and unread else f"${{{name}}}"
                value = None if known is None or value is None else value + known
                continue
            if kind == "sub" and params is not None and re.search(r"\$\{?[1-9@*#]", part):
                raise Unread
            shown += part
            if kind == "sub":
                value = None
            elif value is not None:
                if kind == "quoted" and part == '"':
                    continue
                if kind == "quoted" and part[:1] == "'":
                    part = part[1:-1]
                value += part
        return shown, value

    def assign(self, name, plus, parts, params, sep=";"):
        """Take one NAME=value or NAME+=value; return it as written out."""
        if SPECIAL.match(name):
            raise Unread
        twice = name in self.assigned
        self.assigned.add(name)
        if twice or plus or sep == "&&" or params is not None or any(kind == "use" for kind, _ in parts):
            self.derived.add(name)
        shown, value = self.filled(parts, params)
        if plus:
            value = None if value is None or name not in self.values else self.values[name] + value
        if value is not None and SETTLED.match(value) and value:
            self.values[name] = value
        else:
            self.values.pop(name, None)
        return f"{name}{plus}={shown}"

    def run(self, commands, params=None):
        """Write out each command; params are the words of the call, inside a function."""
        tentative, local = set(), {}
        for index, (sep, words, heredoc) in enumerate(commands):
            if sep == "def":
                self.defined.add(words)
                continue
            if sep == ";":
                for name in tentative:
                    self.values.pop(name, None)
                tentative = set()
            following = commands[index + 1][0] if index + 1 < len(commands) else ";"
            piped = "|" in (sep, following)
            redirects, rest = [], []
            for item in words:
                if item[0] == "word":
                    rest.append(item[1])
                else:
                    redirects.append(item[1] + self.filled(item[2], params)[0])
            pairs = []
            while rest:
                head = "".join(part for kind, part in rest[0] if kind == "text")
                found = ASSIGNMENT.match(head)
                if not found or any(kind != "text" for kind, _ in rest[0][:found.end()]):
                    if re.match(rf"{NAME}\[", head) and "=" in head:
                        raise Unread
                    break
                pairs.append((found.group(1), found.group(2), rest.pop(0)[found.end():]))
            shown = []
            if not rest:
                if redirects or piped:
                    raise Unread
                shown = [self.assign(name, plus, parts, params, sep) for name, plus, parts in pairs]
                if sep == "&&":
                    tentative.update(name for name, _, _ in pairs)
            else:
                filled = [self.filled(parts, params) for parts in rest]
                program = "".join(part for kind, part in rest[0] if kind == "text")
                if any(kind != "text" for kind, _ in rest[0]) or not PROGRAM.match(program):
                    raise Unread
                if program in self.line.functions:
                    if program not in self.defined:
                        raise Unread
                    if pairs or any(value is None or not SETTLED.match(value) or not value
                                    for _, value in filled[1:]):
                        raise Unread
                    self.call(program, [value for _, value in filled[1:]], sep, piped)
                    if redirects:
                        self.emit(";", ": " + " ".join(redirects))  # whatever the body returned
                    continue
                if program == "local" and params is not None and not (pairs or redirects or piped):
                    for parts in rest[1:]:
                        head = "".join(part for kind, part in parts if kind == "text")
                        found = ASSIGNMENT.match(head)
                        name = found.group(1) if found else head
                        if not re.fullmatch(NAME, name) or sep != ";":
                            raise Unread
                        local.setdefault(name, self.values.get(name))
                        if found:
                            shown.append(self.assign(name, found.group(2), parts[found.end():], params))
                        else:
                            self.values.pop(name, None)
                else:
                    self.check(program, filled[1:])
                    before = [f"{name}{plus}={self.filled(parts, params)[0]}" for name, plus, parts in pairs]
                    shown = before + [text for text, _ in filled]
            self.emit(sep, " ".join(shown + redirects), heredoc)
        for name in tentative:
            self.values.pop(name, None)
        for name, old in local.items():
            self.values.pop(name, None)
            if old is not None:
                self.values[name] = old

    def check(self, program, args):
        """Unread for a builtin that sets a variable or moves the flow."""
        if program in UNREAD or program == "local":
            raise Unread
        if program == "set" and not all(value is not None and FLAGS.match(value) for _, value in args):
            raise Unread
        options = {"printf": args[:1], "test": args, "[": args}.get(program, [])
        if any(may_be_v(shown, value) for shown, value in options):
            raise Unread

    def call(self, name, params, sep, piped):
        """Write out a function's body for one call."""
        self.calls += 1
        self.called.add(name)
        if self.calls > CALLS:
            raise Unread
        body = self.line.functions[name]
        if any(sep == "def" or program_of(words) in self.line.functions for sep, words, _ in body):
            raise Unread
        if piped and any(program_of(words) in ("cd", "pushd", "popd") for _, words, _ in body):
            raise Unread  # it moves only the pipe's own shell
        kept = dict(self.values)
        if sep == "&&":
            self.emit("&&", ":")
        self.run(body, params)
        if piped:
            self.values = kept
        elif sep == "&&":
            for key in [key for key in self.values if self.values[key] != kept.get(key)]:
                del self.values[key]

    def emit(self, sep, text, heredoc=""):
        """Add one written-out command; : stands for one that leaves no word."""
        text = text or ":"
        joint = {"&&": " && ", "|": " | "}.get(sep, "\n") if self.out else ""
        if heredoc:
            text += "\n" + heredoc.rstrip("\n")
        self.size += len(text)
        if self.size > LIMIT:
            raise Unread
        self.out.append(joint + text)
