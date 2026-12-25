"""Gate: which words of a command are a plugin script being run, not written (split from gate_trust.py)."""
import collections
import os
import re


def trust():
    """Return gate_trust (read when called: it imports this module, and a test patches its PLUGIN_ROOT)."""
    import gate_trust
    return gate_trust


HEREDOC_START = re.compile(r"<<-?\s*\\?(['\"]?)([A-Za-z_]\w*)\1")
RUNS_SCRIPT = re.compile(r"""(?P<lead>^|[;&|(]|\b(?:then|do|else))\s*(?:python[\d.]*|py[ \t]+-3(?:\.\d+)?)"""
                         r"""(?:[ \t]+-[BEIOSsuqv]+)*[ \t]+"""
                         r"""(?P<script>"[^"\n]*"|'[^'\n]*'|[^\s'"|;&<>()`]+)""")
VARIABLE_SET = re.compile(r"\beval\b|\b(?:unset|read|export|declare|typeset|local|readonly|mapfile|readarray)\b[^\n]*"
                          r"\bCLAUDE_(?:SKILL_DIR|PLUGIN_ROOT)\b|\bCLAUDE_(?:SKILL_DIR|PLUGIN_ROOT)\s*\+?=|printf\s+-v")


ASSIGNMENT = re.compile(r"""(?:^|[;&|(\n]|\b(?:then|do|else))[ \t]*([A-Za-z_]\w*)="""
                        r"""("[^"\n$`]*"|'[^'\n]*'|[^\s'"|;&<>()`$]+)""")
VARIABLE_BUILT = r"\b(?:eval|unset|export|declare|typeset|local|readonly|read|mapfile|readarray)\b[^\n]*\b{name}\b"
# each place that sets a name, in any form
SET = re.compile(r"(?<![\w-])([A-Za-z_]\w*)(?:\[[^\]\n]*\])?\+?=|\bfor\s+([A-Za-z_]\w*)")


def held_names(text):
    """Return {name: value} for a name the command line assigns once, in the plain form `NAME=value` at the start of a
    command, and never sets any other way (export, unset, read, eval, for, printf -v, a second assignment of any form):
    the values a script word may be built from."""
    found = {}
    for name, value in ASSIGNMENT.findall(text):
        found[name] = None if name in found else value.strip("\"'")
    if re.search(r"\beval\b|printf\s+-v|\b(?:let|declare|typeset|getopts)\b|\bIFS=", text):
        return {}
    times = collections.Counter(plain or loop for plain, loop in SET.findall(text))
    return {name: value for name, value in found.items()
            if value and times[name] == 1 and not re.search(VARIABLE_BUILT.format(name=re.escape(name)), text)}


LEADING = re.compile(r"""[ \t\n]*([A-Za-z_]\w*)=("[^"\n`\\]*"|'[^'\n]*'|[^\s'"|;&<>()`\\]+)[ \t]*(?:;(?!;)|\n)""")
# names a shell sets or reads itself: what the line gives them is not what a later word finds there
OWN_MEANING = re.compile(r"_|IFS|[FM]?PATH|CDPATH|(?:OLD)?PWD|S?RANDOM|SECONDS|LINENO|REPLY|EPOCH\w*|OPT\w+|BASH\w*"
                         r"|FUNCNAME|E?UID|PPID|GROUPS|ARGV|(?:PIPE)?STATUS", re.IGNORECASE)
# a plain call after the names: python, flags that take no value, one name, words with no shell syntax but `$NAME`
CALL = re.compile(r"""[ \t\n]*python3?(?:[ \t]+-[BEIOSsuqv]+)*[ \t]+(?:"\$\w+"|"\$\{\w+\}"|\$\w+|\$\{\w+\})"""
                  r"""(?:[ \t]+(?:"(?:[^"$`\\\n]|\$(?:[A-Za-z_]|\{\w+\}))*"|'[^'\n]*'|\$(?:[A-Za-z_]|\{\w+\})"""
                  r"""|[^\s'"|;&<>()`\\$#{}!*?\[\]])+)*[ \t]*(?:&&|;(?!;)|\n|$)""")
LONGEST = 4096  # characters of a value filled from other names


def script_names(text):
    """Return {name: value} for the names a script word may be read from: only those the line starts with, each a whole
    command `NAME=value` that ends in `;` or a line end, and only where nothing but plain calls (CALL) follows them."""
    held, at, use = {}, 0, trust().VARIABLE_USE
    while found := LEADING.match(text, at):
        name, value = found.groups()
        if value[0] != "'":
            value = use.sub(lambda one: held.get(one.group(1) or one.group(2), "$"), value)
        if name in held or OWN_MEANING.fullmatch(name) or "$" in value or len(value) > LONGEST:
            return {}
        held[name], at = value.strip("\"'"), found.end()
    while text[at:].strip(" \t\n"):
        found = CALL.match(text, at)
        if not found:
            return {}
        at = found.end()
    return held


def plugin_script(word, text, held=None):
    """Return the real path of the plugin script a python command's script word names, else None.

    The word must be absolute once ${CLAUDE_SKILL_DIR} or ${CLAUDE_PLUGIN_ROOT} is filled from the hook's own
    environment (no other variable, no glob, no substitution, no backslash off Windows, a name the command never
    sets), and must resolve to an existing file under the scripts folder of the plugin this gate runs from. A name
    that is unset, or that leads anywhere else, is not a plugin script: it stays a word as before.
    """
    t = trust()
    word = word[1:-1] if word[:1] in "\"'" and word[-1:] == word[:1] else word
    held = held or {}
    for found in t.VARIABLE_USE.finditer(word):
        name = found.group(1) or found.group(2)
        if name in held:
            continue
        if name not in t.SCRIPT_VARIABLES or not os.environ.get(name) or VARIABLE_SET.search(text):
            return None
    word = t.VARIABLE_USE.sub(lambda found: held.get(found.group(1) or found.group(2)) or os.environ.get(
        found.group(1) or found.group(2), ""), word)
    if not os.path.isabs(word) or re.search(r"[$`*?\[\]{}~]", word) or "\\" in word and os.path.sep != "\\":
        return None  # a backslash is an escape to bash, so it is a path only where it is the separator (Windows)
    path, scripts = os.path.realpath(word), t.folded(os.path.join(t.PLUGIN_ROOT, "scripts")) + os.sep
    return path if os.path.isfile(path) and t.folded(path).startswith(scripts) else None


def without_plugin_scripts(text):
    """Return the command text with the script word of each `python <plugin script>` command left out.

    Running a plugin script is not writing it: the script word of a command whose program is python and whose script
    is one of the plugin's own (plugin_script) is dropped, so the reply piped into `save-findings` that happens to
    name an action (move, link, copy) does not make the script's own path a written path. Only that one word goes:
    every other word, a second mention of the script included, is judged as before. A heredoc body is data and is
    left as it is. A variable that holds the plugin's scripts folder, assigned once, and used only as the script word
    of such a command, is a read too: its assigned value is left out as well.
    """
    t, original = trust(), text
    held, lines, waiting, used = held_names(text), text.split("\n"), [], {}
    for number, line in enumerate(lines):
        if waiting:
            waiting = waiting[1:] if line.strip() == waiting[0] else waiting
            continue
        for found in reversed(list(RUNS_SCRIPT.finditer(line))):
            if plugin_script(found.group("script"), text, held):
                for name in t.VARIABLE_USE.findall(found.group("script")):
                    used[name[0] or name[1]] = used.get(name[0] or name[1], 0) + 1
                line = line[:found.start("script")] + line[found.end("script"):]
        lines[number] = line
        waiting = [name for _, name in HEREDOC_START.findall(line.replace("<<<", "   "))]
    text = "\n".join(lines)
    for name in held:  # `M=<plugin>/scripts` whose every use is the script word of a plugin script run: a read
        if used.get(name) and used[name] == sum(1 for found in t.VARIABLE_USE.findall(original) if name in found):
            text = re.sub(rf"(?<![\w])({name})=(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s'\"|;&<>()`$]+)", r"\1=", text, count=1)
    return text


def without_own_folder(text):
    """Return the text with this plugin's own folder blanked, so that a word of that path (copy, move, link) is not
    read as a call that writes. Only the pattern search reads this; the words are taken from the text as it stands."""
    own = trust().PLUGIN_ROOT
    named = os.environ.get("CLAUDE_PLUGIN_ROOT", "")
    roots = {own, named if named and os.path.realpath(named) == own else own}
    forms = {form for root in roots for form in (root, root.replace("\\", "/"))}
    for root in sorted(forms, key=len, reverse=True):
        text = re.sub(re.escape(root) + r"(?![\w.-])", "PLUGIN", text)
    return text


# what can fill a variable after the shell has left it as written: a later shell, or code that asks the environment;
# only Python code is let off, as the other interpreters have their own ways to put values into a string
FILLS_LATER = re.compile(r"""\b(?:perl|ruby|node|deno|bun)|"""
                         r"""expandvars|environ|getenv|env\b|system|subprocess|popen|exec|eval|spawn|shell|envsubst"""
                         r"""|runpy|import_module|importlib|startfile|posix|pty\b|multiprocessing"""
                         r"""|sh\b|source\b|child_process|template|substitute|chmod|qx|%x|__|\$\(|`|\$'"""
                         r"""|['"]\s*\||\|\s*['"]|(?:^|[;&|(\n])[ \t]*(?:\.\.?/|/|\.[ \t])"""
                         r"""|\bmake\b|\b(?:npm|yarn|pnpm|parallel)\b|subst_vars"""
                         r"""|(?:\bthen|\bdo|\{|\btimeout(?:[ \t]+[\w=.-]+){0,6}?[ \t])"""
                         r"""[ \t]*\.(?:[ \t]|\.?/)""", re.IGNORECASE)
# a ${...} that is more than a name, or $[...]: the shell may fill a variable inside it, whatever its quotes look like
SHELL_FILLS = re.compile(r"\$\{(?!\w+\})|\$\[")


# programs that run nothing a line has written; one of them may be python, once
HARMLESS = re.compile(r"python[\d.]*|py|mkdir|cd|cat|echo|printf|ls|head|tail|wc|grep|true|test")
REDIRECT = re.compile(r"(?<!\d)\d*(?:<<-?|>>|>&|>\||[<>])[ \t]*&?[ \t]*[^\s;&|()<>]*")


def runs_nothing_written(bare):
    """Say whether a line, its quoted words and heredoc bodies taken out, starts only harmless programs and one python
    at most: what it writes it then cannot also run."""
    pythons = 0
    for command in re.split(r"[;&|\n(){}]", REDIRECT.sub(" ", bare)):
        program = next((word for word in command.split() if not re.match(r"[A-Za-z_]\w*=", word)), "")
        if program and not HARMLESS.fullmatch(program):
            return False
        pythons += program.startswith("py")
    return pythons <= 1


def literal_spans(text):
    """Return the (start, end) spans of a command text the shell passes on as written: inside single quotes, and the
    body of a heredoc whose delimiter is quoted. None when the quotes or a delimiter are not plainly read, or when the
    line starts a program that could run what it writes."""
    spans, waiting, quote, at, opened, bare = [], [], "", 0, 0, []
    for line in text.split("\n"):
        start, at = at, at + len(line) + 1
        if waiting and not quote:
            if line.strip() == waiting[0][0]:
                waiting.pop(0)
            elif waiting[0][1]:
                spans.append((start, at))
            elif SHELL_FILLS.search(line):
                return None
            continue
        here = 0
        bare.append("\n")
        while here < len(line):
            char = line[here]
            if not quote and not (char == "#" and (not here or line[here - 1] in " \t;&|(")):
                bare.append("_" if char in "'\"\\" else "<<_" if line.startswith("<<", here) else char)
            if quote == "'":
                if char == "'":
                    spans.append((opened, start + here))
                    quote = ""
            elif SHELL_FILLS.match(line, here):
                return None
            elif char == "\\":
                here += 1
            elif quote:
                quote = "" if char == quote else quote
            elif char in "'\"":
                quote, opened = char, start + here
            elif char == "#" and (not here or line[here - 1] in " \t;&|("):
                break
            elif line.startswith("<<<", here):
                return None
            elif line.startswith("<<", here):
                found = HEREDOC_START.match(line, here)
                if not found or line[found.end():found.end() + 1] not in ("", " ", "\t", ";", "&", "|", "<", ">", ")"):
                    return None
                waiting.append((found.group(2), bool(found.group(1)) or "\\" in found.group(0)))
                here = found.end() - 1
            here += 1
    return None if quote or not runs_nothing_written("".join(bare)) else spans


def shell_filled(text):
    """Return the text with the plugin's variables filled where something fills them: everywhere, unless nothing but
    the shell could and the shell leaves that place as written. A text that only names a variable there is data."""
    fill = trust().filled
    spans = None if FILLS_LATER.search(text) else literal_spans(text)
    if spans is None:
        return fill(text)
    out, last = [], 0
    for first, end in spans:
        out += [fill(text[last:first]), text[first:end]]
        last = end
    return "".join([*out, fill(text[last:])])


BRACKETS = re.compile(r"(openSync(?=\s*\())?(open(?=\s*\())?\s*\(|\)|,|['\"][wa]")
WRITE_MODE = re.compile(r"""\s*(?:mode\s*=\s*)?['"][rbt]*[wax+]""")


def opens_to_write(text):
    """Say whether an open call has a writing mode after a comma, or an openSync call a writing flag, however many
    calls stand before it inside its brackets. One pass, left to right."""
    stack, inside = [], {"openSync": 0, "open": 0}
    for found in BRACKETS.finditer(text):
        token = found[0]
        if token == ")":
            if stack and (call := stack.pop()):
                inside[call] -= 1
        elif token == ",":
            if inside["open"] and WRITE_MODE.match(text, found.end()):
                return True
        elif token.endswith("("):
            call = found[1] or found[2]
            stack.append(call)
            if call:
                inside[call] += 1
        elif inside["openSync"]:
            return True
    return False


def writes(text, patterns):
    """Say whether a command text writes: an open call with a writing mode, or one of the writing calls."""
    plain = without_own_folder(text)
    return opens_to_write(plain) or any(pattern.search(plain) for pattern in patterns)


def plain_way(how):
    """Return what more to say where an interpreter's call was refused only for text that names the plugin."""
    said = " To only write text that names the plugin, write the file with the file tool."
    return said if "interpreter" in how else ""
