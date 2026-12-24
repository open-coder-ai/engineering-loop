"""Shell quoting that nests: where a quoted string, a $(...), a ${...} or a backtick ends, as bash reads it."""
import re

from gate_base import tick


def comment_at(text, index):
    """Say whether the # at index starts a shell comment: it begins a word (after a space, ; & | or a parenthesis)."""
    if text[index] != "#":
        return False
    if index == 0:
        return True
    slashes = len(text[:index - 1]) - len(text[:index - 1].rstrip("\\"))
    if text[index - 1] not in " \t\n;&|()" or slashes % 2:
        return False
    return text[index - 1] != ")" or not ends_substitution(text, index - 1)


def ends_substitution(text, end):
    """Say whether the ) at end closes a $(...): a word goes on after it, so a # there starts no comment."""
    start = text.rfind("$(", 0, end)
    while start >= 0:
        tick()
        if opens(text, start, "$(") and closing(text, start + 2) == end:
            return True
        start = text.rfind("$(", 0, start)
    return False


def single_end(text, start):
    """Return where the single quote opened at start closes; the end when it never does."""
    end = text.find("'", start + 1)
    return len(text) if end < 0 else end


def escaped_end(text, start, mark):
    """Return the first mark at or after start that no backslash escapes (a backtick, or the quote of $'...')."""
    index = start
    while index < len(text):
        tick()
        if text[index] == "\\":
            index += 1
        elif text[index] == mark:
            return index
        index += 1
    return len(text)


def opens(text, index, sign):
    """Say whether $( or ${ starts at index: its $ is not the second of the $$ that names the shell's process."""
    if not text.startswith(sign, index):
        return False
    before = index
    while before and text[before - 1] == "$":
        before -= 1
    slashes = before - len(text[:before].rstrip("\\"))
    return not (index - before - slashes % 2) % 2


def is_sum(text, index):
    """Say whether the $(( or (( at index is arithmetic: the two ) that close it stand together. Otherwise it is a
    substitution (or a subshell) that starts with a subshell, and runs commands."""
    opened = 3 if text[index] == "$" else 2
    end = closing(text, index + opened)
    return text[end + 1:end + 2] == ")"


def nested_end(text, index):
    """Return where the $(...), ${...} or backtick that starts at index ends, or None when none starts there."""
    if opens(text, index, "$("):
        return closing(text, index + 2)
    if opens(text, index, "${"):
        return brace_end(text, index + 2)
    return escaped_end(text, index + 1, "`") if text[index] == "`" else None


def double_end(text, start):
    """Return where the double quote opened at start closes: a quote inside $(...), ${...} or backticks is theirs."""
    index = start + 1
    while index < len(text):
        tick()
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == '"':
            return index
        end = nested_end(text, index)
        index = index + 1 if end is None else end + 1
    return len(text)


def quote_end(text, index):
    """Return where the quoted string that starts at index ends ('...', "..." or $'...'), or None."""
    if text[index] == "'":
        return single_end(text, index)
    if text[index] == '"':
        return double_end(text, index)
    return escaped_end(text, index + 2, "'") if text.startswith("$'", index) else None


def brace_end(text, start):
    """Return where the ${ opened just before start closes. Single quotes pair here even inside "...", as bash pairs
    them to find the end (what they hold there still runs: gate_shell_split.substitutions reads it)."""
    index = start
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "}":
            return index
        end = quote_end(text, index)
        if end is None:
            end = nested_end(text, index)
        index = index + 1 if end is None else end + 1
    return len(text)


# what a command may follow, so that a case or an esac there is the shell's word and not an argument
BEFORE_COMMAND = re.compile(r"(?:^|[(;&|\n{)]|(?<![\w$])(?:then|do|else|if|while|until|elif|time|!))[ \t]*$")
ESAC = re.compile(r"esac(?![\w$=-])")


def command_word(text, index):
    """Say whether the word at index stands where a command starts."""
    return bool(BEFORE_COMMAND.search(text, max(0, index - 80), index))


def case_opens(text, index):
    """Return where the patterns of the case command that starts at index begin, or None when none starts there."""
    if not (text.startswith("case", index) and text[index + 4:index + 5] in (" ", "\t") and command_word(text, index)):
        return None
    at = index + 4
    while text[at:at + 1] in (" ", "\t"):
        at += 1
    while at < len(text) and text[at] not in " \t\n;&|()<>":
        tick()
        end = quote_end(text, at)
        if end is None:
            end = nested_end(text, at)
        at = at + (2 if text[at] == "\\" else 1) if end is None else end + 1
    while text[at:at + 1] in (" ", "\t", "\n"):
        at += 1
    return at + 2 if text.startswith("in", at) and text[at + 2:at + 3] in (" ", "\t", "\n") else None


def case_step(text, index, cases, depth):
    """Read a case command's own signs at index: its patterns' brackets, ;; and esac. Return where to go on, or None
    when the character is not one of them."""
    if not cases or cases[-1][0] != depth:
        return None
    pattern = cases[-1][1]
    if ESAC.match(text, index) and (command_word(text, index) or pattern and text[index - 1] in " \t\n"):
        cases.pop()
        return index + 4
    if not pattern:
        if text.startswith((";;", ";&"), index):
            cases[-1][1] = True
            return index + 2
        return None
    if text[index] == "(":  # the pattern's optional bracket, or one of an extended glob such as @(a|b)
        return closing(text, index + 1) + 1 if text[index - 1] in "@+?*!" else index + 1
    if text[index] == ")":
        cases[-1][1] = False
        return index + 1
    return None


def closing(text, start):
    """Return where the parenthesis opened just before start closes, quotes respected; the end when it never does."""
    depth, index, cases = 1, start, []
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "`":
            end = escaped_end(text, index + 1, "`")
        elif opens(text, index, "${"):
            end = brace_end(text, index + 2)
        else:
            end = quote_end(text, index)
        if end is not None:
            index = end + 1
            continue
        if comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        after = case_opens(text, index) if char == "c" else None
        if after is not None:
            cases.append([depth, True])
            index = after
            continue
        after = case_step(text, index, cases, depth) if cases else None
        if after is not None:
            index = after
            continue
        if char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return index
        index += 1
    return len(text)


def bare(region):
    """Return a nested region of a double-quoted string with its own double quotes taken out and every quote character
    that is text escaped, so a flat reading of the string around it ends where bash ends it."""
    out, single, index = [], False, 0
    while index < len(region):
        tick()
        char = region[index]
        if single:
            single = char != "'"
            out.append("\\" + char if char in '"\\' else char)
        elif char == "\\":
            out.append(region[index:index + 2])
            index += 2
            continue
        elif char != '"':
            single = char == "'" and region.find("'", index + 1) >= 0
            out.append(char)
        index += 1
    return "".join(out)


ASSIGNING = re.compile(r"[A-Za-z_]\w*(?:\[\w*\])?\+?=")


def held(region):
    """Return a region of an assigned value with its unquoted blanks escaped: bash splits no words there."""
    out, index, ticks = [], 0, region.startswith("`")
    while index < len(region):
        tick()
        end = None if ticks else quote_end(region, index)  # a quote between backticks opens nothing outside them
        if region[index] == "\\":
            end = index + 1
        elif region[index] == "`" and not ticks:
            end = escaped_end(region, index + 1, "`")
            out.append(held(region[index:end + 1]))
            index = end + 1
            continue
        if end is None:
            out.append("\\" + region[index] if region[index] in (" \t\"'" if ticks else " \t") else region[index])
            index += 1
        else:
            out.append(region[index:end + 1])
            index = end + 1
    return "".join(out)


def flat(text):
    """Return a fragment as a flat quote reader (shlex) may split it: each word ends where bash ends it."""
    nests = "$(" in text or "${" in text or "`" in text or "=(" in text
    if not (nests and ('"' in text or "=" in text)) and "$'" not in text:
        return text
    out, index, word = [], 0, 0  # word: where the word being read starts
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\":
            out.append(text[index:index + 2])
            index += 2
        elif text.startswith("$'", index):
            end = escaped_end(text, index + 2, "'")
            out.append("$'" + text[index + 2:end].replace("\\'", "'\\''") + text[end:end + 1])
            index = end + 1
        elif char == "'":
            end = single_end(text, index)
            out.append(text[index:end + 1])
            index = end + 1
        elif char == '"':
            end, at = double_end(text, index), index + 1
            out.append(char)
            while at < min(end, len(text)):
                inner = None if text[at] == "\\" else nested_end(text, at)
                if inner is None:
                    step = 2 if text[at] == "\\" else 1
                    out.append(text[at:at + step])
                    at += step
                else:
                    out.append(bare(text[at:inner + 1]))
                    at = inner + 1
            out.append(text[end:end + 1])
            index = end + 1
        else:
            end = closing(text, index + 1) if char == "(" and text[index - 1:index] == "=" else nested_end(text, index)
            if end is not None and ASSIGNING.match(text, word):
                out.append(held(text[index:end + 1]))
                index = end + 1
                continue
            out.append(char)
            index += 1
            word = index if char in " \t\n;&|()<>" else word
    return "".join(out)
