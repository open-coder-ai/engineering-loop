"""Reading a simple command for the script it runs: the word that names it, and whether it is the plugin's own."""
import os
import re

PYTHON = re.compile(r"python[\d.]*w?|py|pypy[\d.]*")
PYTHON_VALUE_FLAGS = ("-W", "-X", "--check-hash-based-pycs")
LIVE = re.compile(r"[$`]")  # a word the shell would still change: the prompt would not show what runs


def script_call(tokens, names):
    """Return (script, its words after the script) when a simple command runs one of the named scripts, else None.

    A python interpreter with its options, then the script's path; or the script itself as the program; or -m and
    the module's name.
    """
    found = locate_script(tokens, names)
    return (found[0], found[2]) if found else None


def script_word(tokens, names):
    """Return the word that names the script a simple command runs (its path as written; None for -m and its module
    name), or None when the command runs none of the named scripts (the caller's)."""
    found = locate_script(tokens, names)
    return found[1] if found else None


def locate_script(tokens, names):
    """Return (script, the word that names it or None for -m, its words after it) or None; see script_call."""
    def named(word):
        """Return the script a word names among the names, else None."""
        base = re.split(r"[/\\]", word)[-1]
        return next((script for script in names if base.casefold() == script.casefold()), None)

    program = re.split(r"[/\\]", tokens[0])[-1].lower()
    program = re.sub(r"\.exe$", "", program)
    script, rest, word = named(tokens[0]), tokens[1:], tokens[0]
    if not script and PYTHON.fullmatch(program):
        index, module = 1, False
        while index < len(tokens) and tokens[index].startswith("-") and tokens[index] != "-":
            flag = tokens[index]
            if flag == "--":
                index += 1
                break
            if flag == "-m" or flag.startswith("-") and not flag.startswith("--") and flag.endswith("m"):
                module = True
                index += 1
                break
            if re.fullmatch(r"-[A-Za-z]*c.*", flag):
                return None  # code given inline is not a script call
            index += 2 if flag in PYTHON_VALUE_FLAGS else 1
        if index < len(tokens):
            script = named(tokens[index] + ".py" if module else tokens[index])
            rest, word = tokens[index + 1:], None if module else tokens[index]
    return (script, word, list(rest)) if script else None


def own_script(word, script, folder):
    """Say whether a word names this plugin's own copy of a step's script: the word, read from the folder the command
    runs in, has the real path of the file in this plugin's scripts folder. Another file of the same name, a
    relative name that leads to one, and -m (no word) are look-alikes."""
    if not word or LIVE.search(word):
        return False
    path = os.path.expanduser(word)
    path = path if os.path.isabs(path) else os.path.join(folder or "", path)
    ours = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    return os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(ours))
