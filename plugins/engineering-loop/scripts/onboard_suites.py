"""The test suites a project's own files offer, and which of them a set of commands does not run."""
import json
import os
import re

import onboard_detect
import onboard_short
from check_sizing import is_test

# the words that say a line runs tests of this kind, whatever stands before them
KINDS = {"node": r"npm|yarn|pnpm|npx|node|jest|vitest|mocha|bunx?|ava|turbo|lerna|nx",
         "python": r"pytest|unittest|tox|nox|python[\d.]*|poetry|uvx?|hatch|pdm", "go": r"go|gotestsum",
         "ruby": r"rspec|rake|rails|ruby|bundle", "php": r"phpunit|pest|paratest|composer|artisan|php",
         "cargo": r"cargo", "dotnet": r"dotnet", "maven": r"mvnw?", "gradle": r"gradlew?"}
WORDS = {kind: re.compile(rf"(?<![\w.-])(?:{words})(?![\w-])") for kind, words in KINDS.items()}
SEVERAL = re.compile(r"^(?:make|just|tox|nox)\b")  # what may run any kind of test
# one that goes through every package below it, so a folder's own suite is run from the top
WHOLE = {"node": re.compile(r"\b(?:jest|vitest|turbo|lerna|nx)\b|--workspaces|\s-ws\b|\bpnpm .*\s(?:-r|--recursive)\b"),
         "python": re.compile(r"\b(?:pytest|tox|nox)\b"), "cargo": re.compile(r"\[workspace\]")}
PROGRAMS = {"tox": "tox.ini", "nox": "noxfile.py"}
STARTED = {kind: re.compile(rf"(?<![\w.-])(?:{words})(?![\w-])") for kind, words in {
    "node": "npm|yarn|pnpm|npx|jest|vitest|mocha", "python": "pytest|unittest|tox|nox",
    "ruby": "rspec|rake|rails", "php": "phpunit|pest|paratest|artisan",
    "go": r"go['\"]?,?\s+['\"]?test", "cargo": "cargo"}.items()}  # in the text of a program that starts tests
ELSEWHERE = re.compile(r"(?:\bcd|--prefix|--cwd|--dir|--directory|(?<!\S)-C)[ =]+[\"']?(?:\./)?([\w.@/-]+)")
NOT_OURS = re.compile(r"^(?:\..*|_.*|node_modules|vendor|third[_-]party|examples?|samples?|demos?|docs?|fixtures|"
                      r"test[_-]?data|templates?|dist|build|out|target|coverage|venv|env)$", re.I)
READ = ("node", "python", "ruby", "php", "go", "cargo")  # kinds whose test files are known by their ending
MANIFESTS = ("package.json", "pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini", "go.mod", "Cargo.toml", "Gemfile",
             "Rakefile", "spec/spec_helper.rb", "test/test_helper.rb", "phpunit.xml", "phpunit.xml.dist")
MOST = 3  # how many further suites a setup runs and an end names
DEEP = 4  # how often one recipe leads to another


def script(root, folder, name):
    """Return a package.json script's text."""
    try:
        found = json.loads(onboard_detect.text_of(os.path.join(root, folder), "package.json") or "{}")
        return str((found.get("scripts") or {}).get(name, ""))
    except (ValueError, AttributeError):
        return ""


def recipe(root, folder, name):
    """Return the lines a Makefile's or justfile's target runs, those of the targets it needs first."""
    at = os.path.join(root, folder)
    text = next(filter(None, (onboard_detect.text_of(at, each) for each in ("Makefile", "makefile", "justfile",
                                                                            "Justfile"))), "")
    found = re.search(rf"(?m)^@?{re.escape(name)}(?![\w./-])[^:=\n]*:(?!=)([^\n]*)((?:\n(?:[ \t][^\n]*)?)*)", text)
    if not found:
        return []
    values = dict(re.findall(r"(?m)^(\w+)[ \t]*[:?]?=[ \t]*(.*)$", text))
    lines = re.sub(r"\\\n\s*", " ", found.group(2)).splitlines()
    return [*(f"make {each}" for each in found.group(1).split("#")[0].split() if re.fullmatch(r"[\w./-]+", each)),
            *(re.sub(r"[$][({](\w+)[)}]", lambda one: values.get(one[1], "make" if one[1] == "MAKE" else ""),
                     line).strip(" \t@-") for line in lines if line.strip())]


def runs(root, line, folder="", deep=0, words_of=None):
    """Return {(kind, folder)} a command line runs, read through scripts and recipes of the project.

    `words_of`: the words of each kind; STARTED holds only those that start tests."""
    found = set()
    for part in re.split(r"&&|\|\||[;|\n]", line):
        moved = ELSEWHERE.search(part)
        at = os.path.normpath(os.path.join(folder, moved.group(1))).replace("\\", "/") if moved else folder
        at = "" if at == "." else at
        if re.match(r"\s*\(?\s*cd\s", part):
            folder = at  # what follows in the line runs there
            continue
        words = part.split()
        inner = []
        for word, after in zip(words, [*words[1:], ""]):
            if word in ("npm", "yarn", "pnpm", "bun"):
                names = [each for each in words[words.index(word) + 1:] if each != "run" and each[0] != "-"
                         and each != (moved and moved.group(1))]
                inner.append(script(root, at, names[0] if names else "test"))
            elif word in ("make", "just"):
                names = [each for each in words[words.index(word) + 1:] if each[0] != "-" and "=" not in each
                         and each != (moved and moved.group(1))]
                inner += [each for name in names or ["test"] for each in recipe(root, at, name)]
            elif re.search(r"\.(?:sh|bash)$", word):
                inner.append(onboard_detect.text_of(os.path.join(root, at), word))
            elif name := PROGRAMS.get(word) or re.search(r"\.(?:py|[cm]?[jt]s|rb)$", word) and word:
                text = onboard_detect.text_of(os.path.join(root, at), name)  # what it names it may start
                found |= {(kind, "*") for kind, held in STARTED.items() if held.search(text)}
        kinds = {kind for kind, held in (words_of or WORDS).items() if held.search(part)}
        for kind in kinds:
            found.add((kind, at))
            whole = part + " ".join(inner) + (onboard_detect.text_of(root, "Cargo.toml") if kind == "cargo" else "")
            if not at and (WHOLE.get(kind) and WHOLE[kind].search(whole) or kind == "node" and '"workspaces"' in
                           onboard_detect.text_of(root, "package.json")):
                found.add((kind, "*"))
        for each in inner if deep < DEEP else []:
            found |= runs(root, each, at, deep + 1, words_of)
    return found


def folders(root):
    """Return the folders at the top that can hold a suite of their own."""
    try:
        return sorted(one.name for one in os.scandir(root) if one.is_dir(follow_symlinks=False)
                      and not NOT_OURS.match(one.name) and re.fullmatch(r"\w[\w.-]*", one.name))
    except OSError:
        return []


def offered(root):
    """Return the suites of single kinds: the top's own, then those a folder's package or module file offers."""
    found = []
    for folder in ["", *folders(root)]:
        for one in onboard_short.candidates(os.path.join(root, folder)):
            kind = next((kind for kind, held in WORDS.items() if held.search(one["command"])), "")
            if not kind or SEVERAL.search(one["command"]) or folder and one["source"] not in MANIFESTS:
                continue
            found.append({"command": f"cd {folder} && {one['command']}" if folder else one["command"], "group": kind,
                          "source": f"{folder}/{one['source']}".lstrip("/"), "folder": folder})
    return [one for one in found if re.fullmatch(r"[\w./ &:=-]+", one["command"])]


def holds_tests(root, folder, kind):
    """Say whether a folder holds a test file of this kind; cargo's tests may stand in any source file."""
    for where, below, names in os.walk(os.path.join(root, folder)):
        below[:] = [name for name in below if not NOT_OURS.match(name)]
        inside = os.path.relpath(where, root).replace("\\", "/")
        if any(kind_of(name) == kind and (kind == "cargo" or is_test(f"{inside}/{name}")) for name in names
               if "." in name):
            return True
    return False


def left_out(root, commands, seen=()):
    """Return the suites these commands do not run: [{command, source, ...}], the first few.

    `seen`: files whose tests a run reported. What no word of the commands tells is taken as run: nothing is claimed.
    """
    held = set().union(*(runs(root, command) for command in commands))
    if not held:
        return []
    found = []
    for one in offered(root):
        kind, folder = one["group"], one["folder"]
        below = [name for name in seen if name.startswith(f"{folder}/" if folder else "") and kind_of(name) == kind]
        if not {(kind, folder), (kind, "*")} & held and not below \
                and (kind not in READ or holds_tests(root, folder, kind)):
            found.append(one)
            held |= {(kind, folder)} | runs(root, one["command"])
    return found[:MOST]


def stopped(root, run):
    """Say whether a red run ended before a suite it runs too, as a recipe does at its first red line: tests of a kind
    it starts are there and it reported none."""
    red = run["loads"] or any(one["status"] == "fail" for one in run["tests"])
    if run["end"] != "fail" or not run["ran"] or not red:
        return False
    seen = {kind_of(one["file"]) for one in run["tests"]} | {kind_of(name) for name in run["loads"]}
    return any(kind in READ and kind not in seen and holds_tests(root, folder.strip("*"), kind)
               for kind, folder in runs(root, run["line"], words_of=STARTED))


def kind_of(name):
    """Return the kind of a test file a run reported, by its ending; go names a folder."""
    end = os.path.splitext(name)[1]
    return {".py": "python", ".rs": "cargo", ".go": "go", "": "go", ".rb": "ruby", ".php": "php"}.get(end) or (
        "node" if re.fullmatch(r"\.[cm]?[jt]sx?", end) else "")


def tried(root, command, runner, seconds, env=None):
    """Return the further suites beside the chosen command, each run once and said; with no runner none is run."""
    found = []
    for one in left_out(root, [command]):
        state, said = "unrun", "not run yet: it runs once after your yes"
        if runner:
            passed, said = runner(one["command"], root, seconds, *([None, env] if env else []))
            state = "passed" if passed else "failed"
        found.append({"command": one["command"], "source": one["source"], "state": state, "said": said})
    return found
