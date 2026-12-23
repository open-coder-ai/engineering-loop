"""Gate: read a call's own assignments, function calls and substitutions as bash runs them, or leave the line alone.

Two readings are made beside the gate's own. written_out() is the call with each settled, derived $NAME written in and
each function body in the place of its calls; it is given only for a line in a small grammar, where nothing can change a
value unseen. holed() is the call with each substitution as one word: its text where that is plain from the line,
else a word nothing settles, so that the words beside it are read as words of the same command.
"""
import os
import re

import gate_heredoc
import gate_lines
import gate_unread
from gate_commands import COMMAND_ENV, LOCALE_ENV, RECORDED_ENV
from gate_shell_split import closing

NAME = r"[A-Za-z_][A-Za-z0-9_]*"
ASSIGNMENT = re.compile(rf"({NAME})(\+?)=")
SETTLED = re.compile(r"[A-Za-z0-9_./:@%+,=-]*\Z")  # a value no quoting, splitting, glob, tilde or brace changes
PROGRAM = re.compile(r"[A-Za-z0-9_./:+-]+\Z|\[\Z|:\Z")
FUNCTION = re.compile(rf"(?:function[ \t]+)?({NAME})[ \t]*\([ \t]*\)[ \t\n]*\{{(?=[ \t\n])")
BODY_END = re.compile(r"\}(?=[ \t\n;]|$)")  # "}#" and "}x" are words, not the end of a body
REDIRECTION = re.compile(r"\d*(?:<<<|<<-?|>>|>\||<>|>&|<&|>|<)|&>>?")
# Builtins and reserved words that set a variable, run text, or move the flow: a line with one is not written out.
UNREAD = frozenset((
    "if then else elif fi for while until do done case esac select function coproc time ! [[ (( { } "
    "read mapfile readarray declare typeset export readonly unset eval source . getopts let wait shift shopt trap "
    "alias unalias enable builtin command exec return exit break continue compgen complete bind history "
    "fc hash").split())
# Names bash gives a value of its own, or that change how a later word or command is read.
SPECIAL = re.compile(r"(?:IFS|PATH|HOME|ENV|CDPATH|SHELLOPTS|GLOBIGNORE|POSIXLY_CORRECT|PROMPT_COMMAND|PS4|PWD|"
                     r"OLDPWD|RANDOM|SRANDOM|SECONDS|LINENO|UID|EUID|PPID|GROUPS|DIRSTACK|HISTCMD|HOSTNAME|OPTIND|"
                     r"OPTARG|REPLY|PIPESTATUS|FUNCNAME|_|BASH\w*|EPOCH\w*|GIT_\w*)\Z")
FLAGS = re.compile(r"-[euxo]+\Z|pipefail\Z|errexit\Z|nounset\Z")  # the words of a set that leaves the positionals
CALLS, LIMIT = 16, 100_000
UNKNOWN = "${__gate_unknown__}"
# The findings the second reading of substitutions adds: what a line writes, removes or sets, wherever it points.
KEPT = ("engineering-loop plugin this gate runs from", "loop's own state", "loop settings:", "driver record:",
        "protected record", "verify checkout", "grants a person gives", "VAR=value assignment",
        "names a command git or a program runs", "GIT_DIR")


# An assignment that may not run: after && or ||, or in a branch or a loop body.
CONDITIONAL = re.compile(rf"(?:&&|\|\||(?<![\w.-])(?:then|else|do))[ \t\n]*({NAME})\+?=")
VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s;&|()<>"'`$])*"""  # a literal value, as the gate keeps one


class Unread(Exception):
    """A line outside the grammar: the gate keeps its own reading of it."""


class Line:
    """The commands of a text, each a list of words and redirections, with the separator before it."""

    def __init__(self, text):
        """Split the text; Unread for anything outside the grammar."""
        self.text, self.commands, self.functions, self.inners = text, [], {}, []
        self.spans = {start: (line, after, quoted)
                      for start, line, after, quoted in gate_heredoc.heredocs(text)}
        self.ends = []  # (delimiter, tabs stripped) of each << still waiting for its body
        self.parse(0, self.commands, body=False)
        if self.ends:
            raise Unread

    def parse(self, at, out, body):
        """Read commands into out from at, to the end of the text or, in a function body, to its closing brace."""
        text, words, sep, heredoc = self.text, [], ";", ""

        def end(next_sep):
            """Close the command being read."""
            nonlocal words, sep, heredoc
            if words or heredoc:
                out.append((sep, words, heredoc))
            elif next_sep not in (";", "\n") or sep in ("&&", "|"):
                raise Unread
            words, sep, heredoc = [], next_sep, ""

        while at < len(text):
            if at in self.spans:
                line, after, quoted = self.spans[at]
                part, last = text[at:after], text[line:after].rstrip("\n")
                word, tabs = self.ends.pop(0) if self.ends else (None, False)
                expands = not quoted and re.search(r"[$`\\]", part)
                if (last.lstrip("\t") if tabs else last) != word or expands or not out:
                    raise Unread
                out[-1] = (out[-1][0], out[-1][1], out[-1][2] + part)
                at = after
                continue
            char = text[at]
            redirect = REDIRECTION.match(text, at)
            if char in " \t":
                at += 1
            elif char == "#":
                stop = text.find("\n", at)
                at = len(text) if stop < 0 else stop
            elif char == "\n":
                if self.ends and at + 1 not in self.spans:
                    raise Unread
                if words:
                    end(";")
                elif sep not in ("&&", "|"):
                    sep = ";"
                at += 1
            elif redirect and text[redirect.end():redirect.end() + 1] != "(":
                stop = redirect.end()
                while text[stop:stop + 1] in (" ", "\t"):
                    stop += 1
                word, stop = self.word(stop)
                if redirect.group(0).lstrip("0123456789") in ("<<", "<<-"):
                    written = "".join(part for _, part in word)
                    self.ends.append((re.sub(r"[\\'\"]", "", written), redirect.group(0).endswith("-")))
                words.append(("redirect", redirect.group(0), word))
                at = stop
            elif text.startswith("&&", at) or char in ";|":
                mark = text[at:at + 2] if text[at:at + 2] in ("&&", "||", ";;", ";&", "|&") else char
                if mark not in ("&&", ";", "|") or not words:
                    raise Unread
                end(mark)
                at += len(mark)
            elif not words and not body and (found := FUNCTION.match(text, at)):
                name = found.group(1)
                if sep != ";" or name in self.functions or name in UNREAD:
                    raise Unread
                self.functions[name] = []
                out.append(("def", name, ""))
                at = self.parse(found.end(), self.functions[name], body=True)
                rest = text[at:].lstrip(" \t")
                if rest and rest[0] not in ";\n#":
                    raise Unread
                at = len(text) - len(rest) + (1 if rest[:1] == ";" else 0)
            elif body and not words and sep == ";" and BODY_END.match(text, at):
                return at + 1
            elif char in "()&<>":
                raise Unread
            else:
                word, at = self.word(at)
                words.append(("word", word))
        if body:
            raise Unread
        end(";")
        return at

    def word(self, at):
        """Return (the parts of the word at at, where it ends): ("text" or "quoted" or "use", text) pairs."""
        text, parts, double, start = self.text, [], False, at
        while at < len(text):
            char = text[at]
            if not double and (char in " \t\n;&|<>()"):
                break
            if char == "\\":
                parts.append(("quoted", text[at:at + 2]))
                at += 2
            elif char == '"':
                parts.append(("quoted", '"'))
                double, at = not double, at + 1
            elif char == "'" and not double:
                stop = text.find("'", at + 1)
                if stop < 0:
                    raise Unread
                parts.append(("quoted", text[at:stop + 1]))
                at = stop + 1
            elif char == "`":
                raise Unread
            elif char == "$":
                at = self.dollar(at, parts)
            else:
                parts.append(("text", char))
                at += 1
        if double or at == start or text[at:at + 1] in ("<", ">") and re.fullmatch(r"\{[^{}]*\}", text[start:at]):
            raise Unread  # {name}>file sets name to the descriptor
        if any(kind == "text" and char == "{" for kind, char in parts) and any(kind == "use" for kind, _ in parts):
            raise Unread  # braces are expanded first, so $X{a,b} names other variables
        return parts, at

    def dollar(self, at, parts):
        """Read what starts with the $ at at into parts; return where it ends."""
        text = self.text
        if text.startswith("$((", at):
            raise Unread
        if text.startswith("$(", at):
            stop = closing(text, at + 2)
            inner = text[at + 2:stop]
            moved = "#" in inner or re.search(r"\bcase\b", inner)  # either can move where it really ends
            if stop >= len(text) or "<<" in inner or moved or "${" in inner and re.search(r"\$\{[^}]*[:=]", inner):
                raise Unread
            self.inners.append(inner)
            parts.append(("sub", text[at:stop + 1]))
            return stop + 1
        found = re.compile(rf"\$(?:({NAME})|\{{({NAME}|[1-9])\}}|([1-9]))").match(text, at)
        if found:
            if found.group(2) is None and text[found.end():found.end() + 1] in (":", "["):
                raise Unread  # zsh changes or indexes the value there: $A:h, $A[1]
            parts.append(("use", found.group(1) or found.group(2) or found.group(3)))
            return found.end()
        if text[at + 1:at + 2] in ("", " ", "\t", "\n", '"', "/", "?", "$", "!"):
            parts.append(("quoted", text[at:at + 2] if text[at + 1:at + 2] in ("?", "$", "!") else "$"))
            return at + (2 if text[at + 1:at + 2] in ("?", "$", "!") else 1)
        raise Unread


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


def written_out(command):
    """Return the command with each function call written out, and each value the gate cannot read itself (one built
    from another variable or from a function's argument) written in where it is used; else None.

    Every use of a name the line assigns is settled, or nothing is given: the gate takes each literal assignment it
    meets as the value, a conditional one too. A body is written where it is called even after &&, and a call's
    redirection as `: > file` behind it: the text may run more than bash does, never less.
    """
    if len(command) > LIMIT or "=" not in command and "()" not in command.replace(" ", ""):
        return None
    try:
        line = Line(gate_lines.joined(command))
        if any(re.search(rf"(?<![\w./-]){name}(?![\w./-])", inner) for inner in line.inners for name in line.functions):
            return None
        run = Run(line)
        run.run(line.commands)
        if set(line.functions) - run.called or run.open & run.assigned:
            return None
    except (Unread, RecursionError):
        return None
    text = "".join(run.out)
    return None if text == command else text


def printed(inner):
    """Return the words a substitution prints where its own text says them (echo, printf %s, a named path), else
    None."""
    words = inner.split()
    if words[:1] == ["echo"]:
        words = words[2:] if words[1:2] == ["-n"] else words[1:]
    elif words[:1] == ["printf"] and len(words) > 2 and re.fullmatch(r"""["']?%s(?:\\n)?["']?""", words[1]):
        words = words[2:]
    elif words[:1] in (["ls"], ["realpath"], ["readlink"]) and len(words) > 1:
        itself = words[0] != "ls" or "-d" in words  # ls of a folder prints what it holds, not its name
        words = [word for word in words[1:] if not word.startswith("-")]
        if not itself and not all(os.path.isabs(word) and os.path.isfile(word) for word in words):
            return None
    else:
        return None
    plain = [word.strip("\"'") for word in words]
    return " ".join(plain) if plain and all(SETTLED.match(word) for word in plain) else None


def holed(command, depth=0):
    """Return the command with each substitution as one word, and += before a git variable read as =."""
    text = command
    if ("$(" in command or "`" in command) and len(command) <= LIMIT:
        layout = {"subs": [], "breaks": [-1]}
        gate_unread.scan(command, layout=layout)
        for sub in reversed(layout["subs"]):
            if sub["kind"] in ("$(", "`") and not sub["body"]:
                said = printed(holed(sub["raw"], depth + 1)) if depth < 4 else None
                text = text[:sub["start"]] + (UNKNOWN if said is None else said) + text[sub["end"]:]
        inert = rf"""\b({LOCALE_ENV.pattern[1:-1]}|{RECORDED_ENV.pattern[1:-1]})="?{re.escape(UNKNOWN)}"?"""
        text = re.sub(inert, r"\1=C", text)
    names = "|".join(COMMAND_ENV)
    return re.sub(rf"(?<![\w$])(GIT_\w+|{names})\+=", r"\1=", text)


def doubted(command):
    """Return the command with every literal value of a name forgotten where one of its assignments may not run and it
    has another: the gate would take the last one written."""
    text = command
    for name in dict.fromkeys(CONDITIONAL.findall(command)):
        assigned = rf"(?<![\w$]){name}="
        if len(re.findall(assigned, command)) > 1:
            text = re.sub(assigned + VALUE + r"(?=[\s;&|)]|$)", lambda _: f"{name}={UNKNOWN}", text)
    return text


def judged(command, cwd, read):
    """Return read's findings for a command, with those of its two other readings.

    Where the command can be written out, what is found there is added, and a refusal that quotes a $ or a
    substitution and does not come again there is dropped: the gate has now read what it could not.
    """
    found = read(command, cwd)
    plain = written_out(command)
    if plain is not None:
        again = read(plain, cwd)
        found = [item for item in found if item in again or "$" not in item] + again
    elif (unsure := doubted(command)) != command:
        found += [item for item in read(unsure, cwd) if "cannot tell whether" in item]
    base = command if plain is None else plain
    other = holed(base)
    if other != base:
        found += [item for item in read(other, cwd) if any(mark in item for mark in KEPT)]
    return list(dict.fromkeys(found))
