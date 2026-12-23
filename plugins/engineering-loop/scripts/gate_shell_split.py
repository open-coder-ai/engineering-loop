"""Shell commands: split a command line into simple commands, and cut out heredocs and substitutions."""
import re
from gate_base import tick
from gate_shell_words import words, comment_at
from gate_heredoc import heredocs
from gate_once import once
import gate_readings


REDIRECT = re.compile(r"&?(?:<<<|<<-?|>>|>\||<>|>|<)(?:&(\d+-?|-)?)?")


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")


PROCESS_FILE = "/dev/fd/63"  # the file bash gives a <(...) or >(...) word


def ansi_quotes(text):
    """Return (start, end, kind) of each unquoted $'...' (ANSI-C) or $"..." (locale) word part in a command fragment."""
    found, quote, index = [], None, 0
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "$" and text[index + 1:index + 2] in ("'", '"'):
            kind, end = text[index + 1], index + 2
            while end < len(text) and text[end] != kind:
                end += 2 if text[end] == "\\" else 1
            found.append((index, end, kind))
            index = end
        index += 1
    return found


def redirect_end(command, index):
    """Return where the redirection that starts at index ends, its file or word included; a bare fd copy has none."""
    found = REDIRECT.match(command, index)
    end = found.end()
    if found.group(1):
        return end
    while end < len(command) and command[end] in " \t":
        end += 1
    if command[end:end + 1] == "(":
        return found.end()
    quote = None
    while end < len(command):
        tick()
        char = command[end]
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char.isspace() or char in ";|&()<>":
            break
        end += 1
    return end


SUBSHELL_LEADERS = ("if", "while", "until", "then", "do", "else", "elif", "!", "{", "time")


def negated_subshell(text):
    """Say whether the text ends in a `!` that starts a command (alone, or after if, while, until, then, do, else,
    elif, `!`, { or time): `!(cmd)` there is a negated subshell, whether or not extglob is on."""
    words = text.split()
    return bool(words) and words[-1] == "!" and text.endswith("!") and text[-2:-1] in ("", " ", "\t") \
        and all(word in SUBSHELL_LEADERS for word in words[:-1])


def simple_commands(command):
    """Return cut_commands(command), cut once in one hook call."""
    pieces = once(("pieces", command, gate_readings.READING["git_bash"]), lambda: tuple(cut_commands(command)))
    return [(depth, text, list(targets)) for depth, text, targets in pieces]


def cut_commands(command):
    """Return (depth change, text, redirection targets) pieces: the command cut at unquoted ; && || | & newlines, ().

    Redirections (>file, 2>&1, &>file, |&) are left out of the text: they are not the command's arguments. The files
    an output redirection writes are kept, as the third item, for the check on the loop's git hooks.
    """
    pieces, text, quote, index, targets = [], "", None, 0, []
    while index < len(command):
        tick()
        char = command[index]
        if quote:
            if char == "\\" and quote == '"' and index + 1 < len(command):
                text += command[index:index + 2]
                index += 2
                continue
            if char == quote:
                quote = None
            text += char
        elif char in "'\"":
            quote = char
            text += char
        elif char == "\\" and index + 1 < len(command):
            text += command[index:index + 2]
            index += 1
        elif comment_at(command, index):
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        elif char in "<>" and command[index + 1:index + 2] == "(" and command[index - 1:index] != char:
            end = closing(command, index + 2)  # <(...) and >(...): commands of their own, one word of this command
            pieces += [(1, "", []), *simple_commands(command[index + 2:end]), (-1, "", [])]
            text += "" if command[:index].rstrip()[-1:] in ("<", ">") else PROCESS_FILE  # `< <(..)` is no word
            index = end + 1
            continue
        elif char in "<>" or char == "&" and command[index + 1:index + 2] == ">" and command[index - 1:index] != "&":
            text = re.sub(r"(?<!\S)\d+$", "", text)
            found, end = REDIRECT.match(command, index), redirect_end(command, index)
            written = command[found.end():end].strip() if ">" in found.group(0) and not found.group(1) else ""
            if written and not written.startswith("("):
                targets += words(written)[:1]
            index = end
            continue
        elif char == "(" and index and command[index - 1] in "@+!?*" and text.endswith(command[index - 1]) \
                and not negated_subshell(text) and closing(command, index + 1) < len(command):
            end = closing(command, index + 1)  # an extglob (@(a|b), +(a), !(a)): one word, as bash reads it
            text += command[index:end + 1]
            index = end + 1
            continue
        elif char == "&" and command[index - 1:index] == "|":
            pass
        elif char in ";|&\n()":
            pieces.append((0, text, targets))
            targets = []
            if char in "()":
                pieces.append((1 if char == "(" else -1, "", []))
            text = ""
        else:
            text += char
        index += 1
    pieces.append((0, text, targets))
    return pieces


def split_heredocs(command):
    """Return (the command with every heredoc body removed, those bodies): the lines are data, not commands.

    Heredocs are found as bash finds them (gate_heredoc): a `<<EOF` in quotes is text, and the delimiter is the whole
    word. In a body whose delimiter is not quoted bash runs each $(...) and backtick, so those are kept as a line of
    their own after the command, where they are read like any other substitution.
    """
    kept, bodies, runs, last = [], [], [], 0
    for start, delimiter_line, after, quoted in heredocs(command):
        tick()
        kept.append(command[last:start])
        last = after
        lines = command[start:delimiter_line].split("\n")[:-1] if delimiter_line > start else []
        bodies += lines
        runs += [] if quoted else [text for line in lines for text in heredoc_substitutions(line)]
    kept.append(command[last:])
    text = "".join(kept)
    if last and last >= len(command):
        text = text[:-1] if text.endswith("\n") else text
    return text + ("\n: " + " ".join(f"$({text})" for text in runs) if runs else ""), bodies


def heredoc_substitutions(line):
    """Return the $(...) and backtick commands bash runs in a line of an unquoted heredoc, where quotes are text."""
    masked = line.replace("'", "\x01").replace('"', "\x02")
    return [text.replace("\x01", "'").replace("\x02", '"') for text in substitutions(masked)]


def without_heredocs(command):
    """Return the command with every heredoc body removed."""
    return split_heredocs(command)[0]


def closing(text, start):
    """Return where the parenthesis opened just before start closes, quotes respected; the end when it never does."""
    depth, quote, index = 1, None, start
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return index
        index += 1
    return len(text)


def substitutions(text):
    """Return the command texts inside $( ) and backticks of a command fragment, except within single quotes."""
    found, index, single, double = [], 0, False, False
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and not single:
            index += 1
        elif single:
            single = char != "'"
        elif char == "'" and not double:
            single = True
        elif char == "#" and not double and comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char == '"':
            double = not double
        elif char == "$" and text[index + 1:index + 2] == "(" and text[index + 2:index + 3] != "(":
            end = closing(text, index + 2)
            found.append(text[index + 2:end])
            index = end
        elif char == "`":
            end = text.find("`", index + 1)
            end = len(text) if end < 0 else end
            found.append(text[index + 1:end])
            index = end
        index += 1
    return found
