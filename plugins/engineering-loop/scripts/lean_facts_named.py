"""The command that runs only the test files the points name, made from an approved test command."""
import os
import re
import shlex

LINKS = re.compile(r"&&|\|\||[;|]")  # what stands between the commands of a line: added words reach the last alone
PYTHON = (".py",)
SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def quoted(words):
    """Return words as one command line."""
    return " ".join(words[:1] + [word if re.fullmatch(r"[\w./:=+@,\\-]+", word) else shlex.quote(word)
                                 for word in words[1:]])


def as_glob(path):
    """Return a path as node's test runner must be given it: it reads [ ] { } * ? as a pattern, not as a name."""
    return re.sub(r"([\[\]{}*?])", r"[\1]", path)


def option(words, flag):
    """Return the value after a flag, or None."""
    return words[words.index(flag) + 1] if flag in words[:-1] else None


def unittest_commands(words, at, files):
    """Return unittest's commands: discover keeps its folders and takes one file name each."""
    rest = words[at + 1:]
    if rest and rest[0] != "discover" and not all(word.startswith("-") for word in rest):
        return [quoted(words[:at + 1] + files)]
    positional = rest[1] if len(rest) > 1 and not rest[1].startswith("-") else None
    start = option(rest, "-s") or positional or "."
    top = option(rest, "-t")
    under = [path for path in files if start in (".", "./") or path.startswith(start.rstrip("/") + "/")]
    head = words[:at + 1] + ["discover", "-s", start] + (["-t", top] if top else [])
    return [quoted(head + ["-p", name]) for name in dict.fromkeys(os.path.basename(path) for path in under)]


def commands(command, text, files):
    """Return the commands that run only these files the way `command` runs tests; [] when that cannot be told.

    `text`: the command with what it stands for (package.json's script, a Makefile).
    """
    words = command.split()
    if words[:1] == ["cd"] or {"&&", "||", ";", "|"} & set(words):
        return []  # a compound command cannot be narrowed by adding words to it
    python = [path for path in files if path.endswith(PYTHON)]
    script = [path for path in files if path.endswith(SCRIPT)]
    for at, word in enumerate(words):
        if os.path.basename(word) in ("pytest", "pytest.exe"):
            kept = [each for each in words[at + 1:] if each.startswith("--") and "=" in each]
            return [quoted(words[:at + 1] + kept + python)] if python else []
        if word == "unittest":
            return unittest_commands(words, at, python) if python else []
    if words[:2] == ["go", "test"]:
        folders = dict.fromkeys("./" + os.path.dirname(path) for path in files if path.endswith(".go"))
        return [quoted(["go", "test", *folders])] if folders else []
    if words[:2] == ["cargo", "test"]:
        names = [os.path.basename(path)[:-3] for path in files if re.fullmatch(r"(?:.*/)?tests/[^/]+\.rs", path)]
        if not names or len(names) != len([path for path in files if path.endswith(".rs")]):
            return []
        return [quoted(["cargo", "test", *(part for name in names for part in ("--test", name))])]
    if words[:2] and words[0] == "node" and "--test" in words:
        kept = [each for each in words if each == "node" or each.startswith("-")]
        return [quoted(kept + [as_glob(path) for path in script])] if script else []
    if words[:1] and words[0] in ("npm", "yarn", "pnpm", "npx", "jest", "vitest") and script \
            and re.search(r"(?<![\w-])(jest|vitest)(?![\w-])|node\s+--test", LINKS.split(text)[-1]):
        joint = ["--"] if words[0] == "npm" and "--" not in words else []
        if re.search(r"(?<![\w-])jest(?![\w-])", text):  # jest reads a file name as a regular expression
            if any(set(path) & set("()[]{}+*?^$|") for path in script):
                script = ["--runTestsByPath", *script]
        elif "vitest" not in text:
            script = [as_glob(path) for path in script]
        return [quoted(words + joint + script)]
    return []
