"""Find the heredocs of a shell command as bash does: outside quotes and comments, the delimiter the whole word."""
from gate_base import tick
from gate_once import once
from gate_shell_quotes import brace_end, opens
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


def bodies(text, start, pending):
    """Return [(body start, delimiter line start, after the delimiter line, quoted)] for the heredocs of one line.

    A body runs to the first line that is the delimiter (blanks around it ignored, which only makes the gate read more
    as commands). In an unquoted heredoc a backslash-newline joins two lines before the comparison.
    """
    found, size = [], len(text)
    for word, quoted in pending:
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
            if line.strip() == word or end >= size:
                found.append((start, position, min(end + 1, size), quoted))
                start = min(end + 1, size)
                break
            position = end + 1
    return found


def heredocs(text):
    """Return found_heredocs(text), read once in one hook call."""
    return list(once(("heredocs", text), lambda: tuple(found_heredocs(text))))


def found_heredocs(text):
    """Return (body start, delimiter line start, after the delimiter line, quoted) of each heredoc in the text.

    One pass that knows quotes, $(...), backticks, arithmetic and comments, so a `<<EOF` that is text is no heredoc.
    Where it cannot tell, it reports no heredoc: the lines after it are then read as commands.
    """
    found, pending, stack, index, size = [], [], ["cmd"], 0, len(text)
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
                stack.append("((" if text.startswith("$((", index) else "(")
                index += 3 if text.startswith("$((", index) else 2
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
        if char == '"':
            stack.append("dq")
        elif char == "`":
            stack.pop() if top == "`" else stack.append("`")
        elif text.startswith("$((", index) or text.startswith("((", index):
            stack.append("((")  # arithmetic: its `<<` is a shift, so nothing in it is a heredoc
            index += 3 if char == "$" else 2
            continue
        elif text.startswith("$(", index) or char == "(":
            stack.append("(")
            index += 2 if char == "$" else 1
            continue
        elif char == ")" and len(stack) > 1 and top == "(":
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
            if word:
                pending.append((word, quoted))
            index = end
            continue
        elif char == "\n" and pending:
            found += bodies(text, index + 1, pending)
            index, pending = found[-1][2], []
            continue
        index += 1
    return found
