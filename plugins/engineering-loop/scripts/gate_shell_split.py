"""Shell commands: split a command line into simple commands, and cut out heredocs and substitutions."""
import re
from gate_base import tick
from gate_shell_words import words
from gate_shell_quotes import closing, comment_at, escaped_end, is_sum, nested_end, opens, quote_end
from gate_heredoc import heredocs, mark_spans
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
    while end < len(command):
        tick()
        closes = quote_end(command, end)
        if closes is None:
            closes = nested_end(command, end)  # a $(...), ${...} or backtick is part of the word, blanks and all
        if closes is not None:
            end = closes + 1
            continue
        if command[end].isspace() or command[end] in ";|&()<>":
            break
        end += 1
    return min(end, len(command))


ARRAY = re.compile(r"(?:^|\s)[A-Za-z_]\w*(?:\[\w*\])?\+?=$")


def glued_end(command, index):
    """Return where the $(...), or the array of NAME=(...), at index ends when its word goes on after it, which a cut
    at its ) would break in two; None otherwise: the cut then reads what it runs."""
    end = closing(command, index + 1) if command[index] == "(" else nested_end(command, index)
    if end is None or end + 1 >= len(command) or command[end + 1] in " \t\n;&|()<>":
        return None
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
    pieces, text, index, targets, unclosed = [], "", 0, [], []
    while index < len(command):
        tick()
        char, end = command[index], quote_end(command, index)
        if end is None and (char == "`" or command.startswith("${", index)):
            end = nested_end(command, index)  # what ` ` runs is read from the word (substitutions); ${ } runs none
        elif end is None and (command.startswith("$(", index) or char == "(" and ARRAY.search(text)):
            end = glued_end(command, index)
        if end is not None and end >= len(command) and not unclosed:  # never closes: the rest is kept as one piece,
            unclosed = [(0, text + command[index:], list(targets))]  # to be refused unread, and read as commands too
        if end is not None and end < len(command):  # a quoted string or level that closes is one run of a word
            text += command[index:end + 1]
            index = end + 1
            continue
        if char == "\\" and index + 1 < len(command):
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
            word = "" if found.group(1) else command[found.end():end].strip()
            for inner in substitutions(word):  # what a redirection's word runs, a here-string's too
                pieces += [(1, "", []), *simple_commands(read_again(inner)), (-1, "", [])]
            written = word if ">" in found.group(0) else ""
            if written and not written.startswith("("):
                targets += [written] if written.startswith(("$(", "`")) else words(written)[:1]
            index = end
            continue
        elif char == "(" and index and command[index - 1] in "@+!?*" and text.endswith(command[index - 1]) \
                and not negated_subshell(text) and closing(command, index + 1) < len(command):
            end = closing(command, index + 1)  # an extglob (@(a|b), +(a), !(a)): one word, as bash reads it
            text += command[index:end + 1]
            index = end + 1
            continue
        elif char == "&" and command[index - 1:index] == "|" and not text:  # |&, not a \| before a &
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
    return pieces + unclosed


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
        runs += [] if quoted else heredoc_substitutions("".join(line + "\n" for line in lines))
    kept.append(command[last:])
    text = "".join(kept)
    if last and last >= len(command):
        text = text[:-1] if text.endswith("\n") else text
    return text + ("\n: " + " ".join(f"$({' ' * text.startswith('(')}{text})" for text in runs) if runs else ""), bodies


def read_again(inner):
    """Return a substitution's text, cut from a command whose heredoc bodies are already out, without its << words:
    read once more they would take the commands after them for bodies. A << that is text stays as it is."""
    for start, end in reversed(mark_spans(inner) if "<<" in inner else []):
        inner = inner[:start] + " " + inner[end:]
    return inner


def heredoc_substitutions(body):
    """Return the $(...) and backtick commands bash runs in an unquoted heredoc's body: quotes are text there, but a
    substitution has quotes of its own and may go on over lines."""
    found, index = [], 0
    while index < len(body):
        tick()
        if body[index] == "\\":
            index += 1
        elif opens(body, index, "$(") and not (body[index + 2:index + 3] == "(" and is_sum(body, index)):
            end = closing(body, index + 2)
            found.append(body[index + 2:end])
            index = end
        elif body[index] == "`":
            end = escaped_end(body, index + 1, "`")
            found.append(re.sub(r"\\([\\`$])", r"\1", body[index + 1:end]))
            index = end
        index += 1
    return found


def without_heredocs(command):
    """Return the command with every heredoc body removed."""
    return split_heredocs(command)[0]


def substitutions(text):
    """Return the command texts inside $( ) and backticks of a command fragment, except within single quotes; in a
    "${...}" the single quotes do not stop what they hold from running."""
    found, index, double, outer = [], 0, False, []
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\":
            index += 1
        elif char == "'" and not double or text.startswith("$'", index) and not double:
            end = quote_end(text, index)
            if any(outer):  # there a $( or ` between the quotes runs, and may end past the closing one
                found += substitutions(text[index + 1 + (char == "$"):end])
                found += [text[at + 2:closing(text, at + 2)] for at in range(index, end) if opens(text, at, "$(")]
            index = end
        elif char == "#" and not double and not outer and comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char == '"':
            double = not double
        elif opens(text, index, "${"):  # a level with quotes of its own
            outer.append(double)
            double = False
            index += 1
        elif char == "}" and outer and not double:
            double = outer.pop()
        elif opens(text, index, "$(") and not (text[index + 2:index + 3] == "(" and is_sum(text, index)):
            end = closing(text, index + 2)
            found.append(text[index + 2:end])
            index = end
        elif char == "`":
            end = escaped_end(text, index + 1, "`")
            escaped = r'\\([\\`$"])' if double and not any(outer) else r"\\([\\`$])"  # what bash unescapes there
            found.append(re.sub(escaped, r"\1", text[index + 1:end]))
            index = end
        index += 1
    return found
