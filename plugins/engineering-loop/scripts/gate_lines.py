"""Join a shell command's backslash-newline continuations as the shell does, outside comments and quotes."""
import re

from gate_heredoc import heredocs
from gate_once import once
from gate_shell_quotes import nested_end

COMMENT = re.compile(r"(?:^|[ \t;&|()])#")


def joined(command, broken=False):
    """Return rejoined(command, broken), read once in one hook call."""
    return once(("joined", command, broken), lambda: rejoined(command, broken))


def rejoined(command, broken):
    """Return the command with each backslash-newline removed, except in single quotes, $'...' and comments.

    With broken, a backslash-newline on a line that holds a # starting a word stays a newline: a comment may end there.
    The body of a quoted heredoc (<<'EOF', <<"EOF", <<\\EOF) is copied as it is: bash keeps its backslash-newlines.
    """
    out, quote, index, size = [], None, 0, len(command)
    verbatim = {start: after for start, _, after, quoted in heredocs(command) if quoted} if "<<" in command else {}
    while index < size:
        if index in verbatim:
            out.append(command[index:verbatim[index]])
            index = verbatim[index]
            continue
        char = command[index]
        pair = command[index:index + 2]
        if quote == "'":
            quote = None if char == "'" else quote
        elif quote == "$'":
            if char == "\\":
                out.append(pair)
                index += 2
                continue
            quote = None if char == "'" else quote
        elif char == "\\":
            if pair != "\\\n":
                out.append(pair)
            elif broken and COMMENT.search(command[command.rfind("\n", 0, index) + 1:index]):
                out.append("\n")
            index += 2
            continue
        elif quote == '"' and (end := nested_end(command, index)) is not None:  # a level with its own quotes
            opened = 1 if char == "`" else 2
            out += [command[index:index + opened], rejoined(command[index + opened:end], broken), command[end:end + 1]]
            index = end + 1
            continue
        elif quote == '"':
            quote = None if char == '"' else quote
        elif pair == "$'":
            quote = "$'"
            out.append(pair)
            index += 2
            continue
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or command[index - 1] in " \t\n;&|()"):
            end = command.find("\n", index)
            end = size if end < 0 else end
            out.append(command[index:end])
            index = end
            continue
        out.append(char)
        index += 1
    return "".join(out)
