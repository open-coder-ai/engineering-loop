"""Gate: split a call into its commands and words, in the small grammar gate_values reads; Unread for anything else."""
import re

import gate_heredoc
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
LIMIT = 100_000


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
