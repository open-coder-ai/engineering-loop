"""Find the heredocs of a shell command as bash does: outside quotes and comments, the delimiter the whole word."""
import os
import re

from gate_base import tick
from gate_once import once
from gate_shell_quotes import brace_end, case_opens, case_step, is_sum, opens
from gate_shell_words import comment_at

BLANKS = " \t"
ENDS_WORD = " \t\n;&|()<>"


def delimiter(text, index):
    """Return (the delimiter bash takes, whether any of it was quoted, where the word ends) for the word at index.

    The word runs to a blank or a shell metacharacter; quotes and backslashes are removed from it. An empty word is no
    heredoc, and says so with an empty delimiter.
    """
    while text[index:index + 1] and text[index] in BLANKS:
        index += 1
    word, quoted = "", False
    while index < len(text) and text[index] not in ENDS_WORD:
        tick()
        char = text[index]
        if char == "\\":
            quoted, word, index = True, word + text[index + 1:index + 2], index + 2
        elif char in "'\"" or text[index:index + 2] in ("$'", '$"'):
            index += 1 if char in "'\"" else 2
            mark = text[index - 1]
            end = index
            while end < len(text) and text[end] != mark:
                end += 2 if text[end] == "\\" and mark == '"' else 1
            quoted, word, index = True, word + text[index:end], end + 1
        else:
            word, index = word + char, index + 1
    return word, quoted, index


def bodies(text, start, pending, substituted=False):
    """Return [(body start, delimiter line start, after the delimiter line, quoted)] for the heredocs of one line.

    A body runs to the first line that is the delimiter and nothing else (with <<-, after its leading tabs). Inside a
    $(...) (substituted) a line that starts with the delimiter and holds a ) after it ends it too, and what follows the
    delimiter is commands again. In an unquoted heredoc a backslash-newline joins two
    lines before the comparison.
    """
    found, size = [], len(text)
    for word, quoted, tabs in pending:
        tick()
        position = start
        while True:
            end = text.find("\n", position)
            end = size if end < 0 else end
            line = text[position:end]
            while not quoted and end < size and (len(line) - len(line.rstrip("\\"))) % 2:
                more = text.find("\n", end + 1)
                more = size if more < 0 else more
                line, end = line[:-1] + text[end + 1:more], more
            mark = line.lstrip("\t") if tabs else line
            closes = substituted and mark.startswith(word) and ")" in mark[len(word):]
            if mark == word or closes or end >= size:
                after = position + len(line) - len(mark) + len(word) if closes else min(end + 1, size)
                found.append((start, position, after, quoted))
                start = after
                break
            position = end + 1
    return found


def heredocs(text):
    """Return found_heredocs(text), read once in one hook call."""
    return list(once(("heredocs", text), lambda: tuple(found_heredocs(text))))


def mark_spans(text):
    """Return (start, end) of each `<<word` bash takes for a heredoc in a text whose bodies are already out."""
    marks = []
    found_heredocs(text, marks)
    return marks


def found_heredocs(text, marks=None):
    """Return (body start, delimiter line start, after the delimiter line, quoted) of each heredoc in the text.

    One pass that knows quotes, $(...), backticks, arithmetic and comments, so a `<<EOF` that is text is no heredoc.
    Where it cannot tell, it reports no heredoc: the lines after it are then read as commands. With a list of marks,
    each `<<word` is put in it and no body is looked for.
    """
    found, pending, stack, index, size = [], [], ["cmd"], 0, len(text)
    cases = []  # [the depth it stands at, whether a pattern is due] of each open case command
    while index < size:
        tick()
        char, top = text[index], stack[-1]
        if char == "\\":
            index += 2
            continue
        if opens(text, index, "${"):  # its quotes are its own, and a << in it is text
            index = brace_end(text, index + 2) + 1
            continue
        if top == "dq":
            if char == '"':
                stack.pop()
            elif text.startswith("$(", index):
                summed = text.startswith("$((", index) and is_sum(text, index)
                stack.append("((" if summed else "$(")
                index += 3 if summed else 2
                continue
            elif char == "`":
                stack.append("`")
            index += 1
            continue
        if char == "'":
            end = text.find("'", index + 1)
            index = size if end < 0 else end + 1
            continue
        if text.startswith("$'", index):
            end = index + 2
            while end < size and text[end] != "'":
                end += 2 if text[end] == "\\" else 1
            index = end + 1
            continue
        if top == "((":
            stack += ["("] if char == "(" else []
            if char == ")" and text.startswith("))", index):
                stack.pop()
                index += 1
            index += 1
            continue
        after = case_opens(text, index) if char == "c" else None
        if after is not None:
            cases.append([len(stack), True])
            index = after
            continue
        after = case_step(text, index, cases, len(stack)) if cases else None
        if after is not None:  # a pattern's ) closes no $(
            index = after
            continue
        if char == '"':
            stack.append("dq")
        elif char == "`":
            stack.pop() if top == "`" else stack.append("`")
        elif (text.startswith("$((", index) or text.startswith("((", index)) and is_sum(text, index):
            stack.append("((")  # arithmetic: its `<<` is a shift, so nothing in it is a heredoc
            index += 3 if char == "$" else 2
            continue
        elif text.startswith("$(", index) or char == "(":
            stack.append("$(" if char == "$" else "(")
            index += 2 if char == "$" else 1
            continue
        elif char == ")" and len(stack) > 1 and top in ("(", "$("):
            stack.pop()
        elif comment_at(text, index):
            end = text.find("\n", index)
            index = size if end < 0 else end
            continue
        elif text.startswith("<<<", index):
            index += 3
            continue
        elif text.startswith("<<", index):
            word, quoted, end = delimiter(text, index + 2 + (text[index + 2:index + 3] == "-"))
            if word and marks is not None:
                marks.append((index, end))
            elif word:
                pending.append((word, quoted, text[index + 2:index + 3] == "-"))
            index = end
            continue
        elif char == "\n" and pending:
            found += bodies(text, index + 1, pending, "$(" in stack)
            index, pending = found[-1][2], []
            continue
        index += 1
    return found


WRITE_HINT = " To write a file that holds such text, use the Write tool."


def write_hint(command):
    """Return WRITE_HINT for a command that puts a here-document into a file, else ''."""
    return WRITE_HINT if "<<" in command and re.search(r"(?<![<>&\d])>>?[ \t]*[\w./~-]+|\btee\b", command) else ""


# a command's first line that only puts a here-document with a quoted end word into a note or a new file, after one cd
# or mkdir of a plain folder at most
_PATH = r"[\w./~-]+"
_NOTE = _PATH + r"\.(?:md|txt|rst|py)"
NOTE_OPEN = re.compile(
    rf"(?:(?P<step>cd|mkdir(?:[ \t]+-p)?)[ \t]+(?P<at>{_PATH})[ \t]*&&[ \t]*)?cat[ \t]*"
    rf"""(?:>>?[ \t]*(?P<to>{_NOTE})[ \t]*<<(?P<tabs>-?)[ \t]*(?P<q>['"])(?P<end>\w+)(?P=q)"""
    rf"""|<<(?P<tabs2>-?)[ \t]*(?P<q2>['"])(?P<end2>\w+)(?P=q2)[ \t]*>>?[ \t]*(?P<to2>{_NOTE}))[ \t]*""")


def a_new_note(found, folder):
    """Say whether the file the line writes is a plain file of its own: in no hidden folder, through no link."""
    base = os.path.join(folder, os.path.expanduser(found["at"])) if found["step"] == "cd" else folder
    target = os.path.expanduser(found["to"] or found["to2"])
    named = [*target.split("/"), *(found["at"] or "").split("/")]
    if any(part.startswith(".") and part not in (".", "..") for part in named):
        return False
    real = os.path.realpath(os.path.join(base, target))
    plain = os.path.normpath(os.path.join(os.path.realpath(base), target))
    return real == plain and (not os.path.exists(real) or os.path.isfile(real))


def without_notes(command, folder="."):
    """Return the first line alone of a command that is nothing but one here-document put into a .md, .txt, .rst or
    .py file; else the command as it is. With anything after it, a later word could run the file."""
    first, _, rest = command.partition("\n")
    found = NOTE_OPEN.fullmatch(first)
    if not found:
        return command
    tabs, end = found["tabs"] or found["tabs2"], found["end"] or found["end2"]
    lines = rest.split("\n")
    close = next((at for at, line in enumerate(lines) if (line.lstrip("\t") if tabs else line) == end), None)
    if close is None or any(lines[close + 1:]) or not a_new_note(found, folder):
        return command
    return first
