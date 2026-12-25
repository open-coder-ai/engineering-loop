"""The command texts a shell is given on its standard input: heredocs, here-strings and printed words piped to it."""
import re
import shlex

from gate_heredoc import heredocs

SHELL = r"(?:[\w./-]*/)?(?:bash|sh|zsh|dash|ksh)(?![\w./-])"
SHELL_WORD = re.compile(r"(?<![\w./-])" + SHELL)
WORD = r"""(?:'[^']*'|"(?:[^"\\]|\\.)*"|[^\s'";|&<>()]+)"""
SHELL_C = re.compile(r"(?<![\w./-])" + SHELL + r"(?:[ \t]+-\w+)*?[ \t]+-\w*c[ \t]+(" + WORD + ")")
HERE_STRING =re.compile(r"<<<\s*(" + WORD + ")")
PRINTED = re.compile(r"\b(?:echo|printf)((?:[ \t]+" + WORD + r")+)[ \t]*\|[ \t]*(?:\S+=\S*[ \t]+)*" + SHELL)


def words(said):
    """Return the words as the shell hands them on, or the text itself when its quoting cannot be read."""
    try:
        return shlex.split(said)
    except ValueError:
        return [said]


def texts(source):
    """Return each text a shell on this command may read as commands.

    A heredoc whose opening line names a shell is that shell's; when none does (a group or a pipe over two lines),
    every heredoc is taken. In an unquoted one the outer shell removes the backslash before a $.
    """
    bodies = []
    for start, end, _, quoted in heredocs(source):
        body = source[start:end] if quoted else source[start:end].replace("\\$", "$")
        bodies.append((source[:start].rstrip("\n").rsplit("\n", 1)[-1], body))
    found = [body for opening, body in bodies if SHELL_WORD.search(opening)] or [body for _, body in bodies]
    for line in source.split("\n"):
        if SHELL_WORD.search(line):
            found += [words(said)[0] for said in HERE_STRING.findall(line) if words(said)]
    for said in PRINTED.findall(source):
        plain = [word for word in words(said) if not word.startswith(("-", "%"))]
        found.append(" ".join(plain).replace("\\n", "\n"))
    for said in SHELL_C.findall(source):  # a shell -c text may itself feed a shell
        inner = words(said)
        found += texts(inner[0]) if inner and len(inner[0]) < len(source) else []
    return [text for text in dict.fromkeys(found) if text.strip()]
