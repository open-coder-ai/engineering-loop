"""Read a GraphQL document for the gh write rules: its mutations' root fields and what createPullRequest names."""
import re


TOKEN = re.compile(r'"""(?:[^\\]|\\.)*?"""|"(?:[^"\\\n]|\\.)*"|#[^\n\r]*|\.\.\.|[A-Za-z_]\w*|[^\s,]')
OPERATIONS = ("query", "mutation", "subscription", "fragment")
VARIABLE = re.compile(r"\$([A-Za-z_]\w*)\s*:")


class Unread(Exception):
    """A word the gate cannot read with certainty; the command is refused."""


def tokens(query):
    """Return a GraphQL document's tokens, comments and commas dropped, each string as one token with its quotes.

    Raises Unread for a document with a string that does not close.
    """
    found = [word for word in TOKEN.findall(query) if not word.startswith("#")]
    if '"' in found:
        raise Unread("a GraphQL query whose string does not close")
    return found


def roots(query):
    """Return the root fields of the mutations a GraphQL document runs, as [(name, argument tokens)].

    A fragment spread at the root of a mutation comes back as "...": the gate cannot say what it runs.
    """
    words, found, kind, braces, parens = tokens(query), [], None, 0, 0
    for at, word in enumerate(words):
        before, after = words[at - 1] if at else "", words[at + 1:at + 2]
        if parens:
            parens += (word == "(") - (word == ")")
        elif word == "(":
            parens = 1
        elif word == "{":
            kind = kind or "query"
            braces += 1
        elif word == "}":
            braces -= 1
            kind = kind if braces else None
        elif braces == 0 and kind is None and word in OPERATIONS and before != "$":
            kind = word
        elif braces == 1 and kind == "mutation" and (word == "..." or re.match(r"[A-Za-z_]", word)):
            if word == "..." or (before != "@" and after != [":"]):
                found.append((word, arguments(words, at + 1)))
    return found


def arguments(words, at):
    """Return the tokens of the argument list that starts at words[at], when one does, else []."""
    if words[at:at + 1] != ["("]:
        return []
    depth, out = 0, []
    for word in words[at:]:
        depth += (word == "(") - (word == ")")
        out.append(word)
        if not depth:
            break
    return out


def literals(args, name):
    """Return what an argument list gives a name: a string literal's text, or None for any other kind of value."""
    found = []
    for at, word in enumerate(args):
        if word == name and args[at + 1:at + 2] == [":"]:
            given = (args[at + 2:at + 3] or [""])[0]
            found.append(given[1:-1] if given.startswith('"') and "\\" not in given else None)
    return found


def shell_expansion(query):
    """Say whether a query text holds a $ or a backtick that is not one of its own variables: a shell expansion."""
    declared = set(VARIABLE.findall(query))
    rest = re.sub(r"\$([A-Za-z_]\w*)", lambda found: "" if found.group(1) in declared else found.group(), query)
    return "$" in rest or "`" in rest
