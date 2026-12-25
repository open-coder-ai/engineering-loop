"""Gate: which words of a command are a plugin script being run, not written (split from gate_trust.py)."""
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


def held_names(text):
    """Return {name: value} for a name the command line assigns once, in the plain form `NAME=value` at the start of a
    command, and never sets any other way (export, unset, read, eval, printf -v, a second assignment): the values a
    script word may be built from."""
    found = {}
    for name, value in ASSIGNMENT.findall(text):
        found[name] = None if name in found else value.strip("\"'")
    if re.search(r"\beval\b|printf\s+-v|\b(?:let|declare|typeset)\b", text):
        return {}
    return {name: value for name, value in found.items()
            if value and not re.search(VARIABLE_BUILT.format(name=re.escape(name)), text)}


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
