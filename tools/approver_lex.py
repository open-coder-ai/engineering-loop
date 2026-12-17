"""The test approver's reading of shell text: here-documents, lines, substitutions and simple commands."""
import re
import shlex

HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w]*)\1")


def strip_heredocs(text):
    """Return the text without the bodies of its here-documents (data, not commands)."""
    lines, out, end = text.split("\n"), [], None
    for line in lines:
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        found = HEREDOC.search(line)
        if found:
            end = found.group(2)
    return "\n".join(out)


def break_lines(text):
    """Return the text with each newline outside quotes turned into `;`."""
    out, quote, escaped = [], "", False
    for char in text:
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "\n":
            char = ";"
        out.append(char)
    return "".join(out)


def substitutions(text):
    """Return the text inside every $(...) and `...` in the text, outermost first."""
    found, index = [], 0
    while True:
        index = text.find("$(", index)
        if index < 0:
            break
        depth, end = 1, index + 2
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        found.append(text[index + 2:end - (1 if depth == 0 else 0)])
        index += 2
    parts = text.split("`")
    found += parts[1::2]
    return found


def segments(text):
    """Return (words, redirect targets) for each simple command in the text; raise ValueError if unreadable."""
    lexer = shlex.shlex(break_lines(strip_heredocs(text)), posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    tokens = list(lexer)
    out, words, targets, index = [], [], [], 0
    while index < len(tokens):
        token = tokens[index]
        if token and all(c in "();<>|&" for c in token):
            if ">" in token:
                nxt = tokens[index + 1] if index + 1 < len(tokens) else ""
                if not (token.endswith("&") and (nxt.isdigit() or nxt == "-")) and nxt:
                    targets.append(nxt)
                index += 1
            elif "<" in token:
                index += 1
            else:
                out.append((words, targets))
                words, targets = [], []
        else:
            words.append(token)
        index += 1
    out.append((words, targets))
    return [(w, t) for w, t in out if w or t]


def unquoted_braces(text):
    """Return True when the text holds a brace expansion ({a,b} or {1..3}) outside quotes, where the shell makes it."""
    plain, quote, escaped = [], "", False
    for char in text:
        if escaped:
            escaped = False
            plain.append(" ")
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = "" if char == quote else quote
            plain.append(" ")
        elif char in "'\"":
            quote = char
        else:
            plain.append(char)
    return bool(re.search(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}", "".join(plain)))
