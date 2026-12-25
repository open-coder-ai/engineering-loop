"""Kinds of ordinary work the facts must say rightly: tests in source files, only tests, and why nothing ran."""
import bisect
import collections
import difflib
import functools
import os
import re

import lean_facts_red as red
import onboard_detect
from check_sizing import is_test

# the verbs test and cover ask for a test when what they name is code, a case or a claim: "test the connection before
# the upload starts" and "cover images must not be cut off" speak of the program
CODE_NAME = r"(?:\w+\(\)|[\w-]+(?:[/._][\w-]+)+|\w*_\w+|(?-i:[a-z]+[A-Z]\w*)|`[^`]+`)"
THING = r"(?:function|method|class|module|helper|parser)"
AFTER = r"\s*(?:$|[.,;:!?)]|(?:with|for|on|when|in|and)\b)"
TEST_VERB = (rf"(?:(?:test|cover)\s+(?:(?:that|how)\b|(?:the\s+)?(?:{CODE_NAME}(?:\s+{THING})?|[\w-]+\s+{THING}){AFTER}"
             r"|(?!page|mode|data|server|account)[\w-]+\s*[.!]?\s*$)"
             r"|cover\b[^.]*\b(?:with\s+(?:\w+\s+){0,2}tests?|(?:edge|corner|error|empty)\s+cases?|branch(?:es)?)\b)")
# the word alone is no request ("a cover page", "a test mode"): it is asked for as a thing, a verb or with a test
ASKS_TEST = re.compile(r"(?i)\b(?:tests?|specs?|coverage)\b(?=\s*(?:$|[.,;:)!?]|(?:for|that|which|to|of|on|about|"
                       r"around|covering|cases?|and|in|when|too|also|as\s+well|please|here|now|by)\b))|"
                       rf"^\s*{TEST_VERB}|"
                       r"\bcover\b[^.]*\bwith\s+(?:a\s+)?tests?\b")
ASKED = "the test asked for is there and passes"
STANDS = "it can't be run without the change, because it stands in the changed file"
NOTHING = "and it names nothing the change adds or changes"
TOO_LARGE = "and a changed file is too large to tell what the change does in it"
MOST_PAIRS = 500_000  # equal line pairs between a file's first and last change: what a comparison costs
NO_TESTS = "There were no tests before"
SLOW = "the tests did not end"
DEFINED = re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:pub(?:\([\w:\s]+\))?\s+)?(?:(?:async|static|unsafe)\s+)*"
                     r"(?:(?:fn|def|class|function|const|let|var|static|type|struct|enum|trait)\s+(?:mut\s+)?(\w+)"
                     r"|func\s+(?:\([^)]*\)\s*)?(\w+))")
ASSIGNED = re.compile(r"^(\w+)\s*(?::[^=]+)?=(?!=)")
IN_FILE_TESTS = re.compile(r"(?m)^[ \t]*#\[cfg\(test\)\]")
COMMENT = ("#", "//", "/*", "*", '"""', "'''")
MISSING = (r"No module named '([\w]+)", r"Cannot find (?:module|package) '((?:@[\w.-]+/)?[\w-]+)",
           r"no required module provides package ([\w./-]+)", r"can't find crate for `(\w+)`")
REASONS = ((r"ECONNREFUSED|ConnectionRefusedError|Connection refused", "connection refused"),
           (r"No module named '([\w.]+)'|Cannot find (?:module|package) '([^']+)'", "module not found: {}"),
           (r"ENOTFOUND|getaddrinfo failed|Name or service not known", "a host name is not found"),
           (r"command not found|executable file not found", "a command is not found"))
MANIFESTS = ("requirements.txt", "pyproject.toml", "setup.py", "package.json", "go.mod", "Cargo.toml")


def outside_tests(source):
    """Return a source file's text before its own test module, when it has one."""
    found = IN_FILE_TESTS.search(source)
    return source[:found.start()] if found else source


def stretch(was, new):
    """Return how many lines two texts share at the start and, after those, at the end."""
    most = min(len(was), len(new))
    head = next((at for at in range(most) if was[at] != new[at]), most)
    tail = next((at for at in range(most - head) if was[-1 - at] != new[-1 - at]), most - head)
    return head, tail


@functools.lru_cache(maxsize=128)
def attributed(source, old):
    """Return ((changed line, its definition's line, name), ...) of a file, or None when too costly to compare."""
    new, was = outside_tests(source).splitlines(), outside_tests(old).splitlines()
    head, tail = stretch(was, new)
    before, after = was[head:len(was) - tail], new[head:len(new) - tail]
    held_before = collections.Counter(before)
    if sum(held_before[line] for line in after) > MOST_PAIRS:
        return None
    wanted = set()
    for tag, _, _, start, end in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag != "equal":
            wanted.update(range(head + start, head + max(end, start + 1)))
    found, depths, held = [], [], []  # the definitions still open, their indents rising
    for at, line in enumerate(new):
        bare = line.lstrip()
        indent = len(line) - len(bare)
        if named := DEFINED.match(line) or ASSIGNED.match(line):
            while depths and depths[-1] >= indent:
                depths.pop()
                held.pop()
            depths.append(indent)
            held.append((at, next(filter(None, named.groups()))))
        if at in wanted and bare and not bare.startswith(COMMENT):
            if above := bisect.bisect_right(depths, indent):
                found.append((at, *held[above - 1]))
    return tuple(found)


def changed_definitions(source, old, test):
    """Return the names of the functions and values whose lines differ, the test's own lines left out.

    None when the file is too large to compare."""
    found = attributed(source, old)
    if found is None:
        return None
    first = source[:source.find(test)].count("\n") if test and test in source else -1
    own = range(first, first + test.count("\n") + 1) if first >= 0 else range(0)
    return {name for at, defined, name in found if at not in own and defined not in own}


def in_file(name, files, old, body, chain):
    """Judge a test that passes and stands in a changed source file: ("", note) shown, else (why, "").

    `old`: that file's text before; `files`: (text now, text before) of each changed file that is no test's."""
    how = "changed" if old and red.text_of(name.partition("::")[0], old, chain) is not None else "new"
    said = f"{how}, and it passes; {STANDS}"
    used = set(red.WORD.findall("\n".join(body.splitlines()[1:]))) - set(chain)
    changed = [changed_definitions(now, was, body) for now, was in files]
    if used & set().union(*filter(None, changed)):
        return "", said
    return f"{name}: {said}, {TOO_LARGE if None in changed else NOTHING}", ""


def text_at(read, path):
    """Return a source file's text, "" when it is not text."""
    try:
        return read(path)
    except UnicodeDecodeError:
        return ""


def sources(changed, side, file, new_text, old_text):
    """Return (text now, text before) of each changed file of the test file's language that is no test's."""
    kind = os.path.splitext(file)[1]
    return [(text_at(new_text, path), text_at(old_text, path)) for path in sorted(changed)
            if not side(path) and path.endswith(kind)]


def only_tests(changed, side, old_text, new_text):
    """Say whether the change holds only tests: test-side files, and source files changed in their tests only."""
    def tests_only(path):
        now = text_at(new_text, path) if path.endswith(".rs") else ""  # only Rust keeps its tests in the source
        return bool(IN_FILE_TESTS.search(now)) and (
            outside_tests(now).strip() == outside_tests(text_at(old_text, path)).strip())

    return bool(changed) and all(side(path) or tests_only(path) for path in changed)


def before_words(why, texts):
    """Return why the old tests were not run: that there were none, when the runner found nothing and none stood."""
    there = any(is_test(path) and not path.endswith(("__init__.py", "conftest.py")) and text.strip()
                for path, text in texts.items())
    return NO_TESTS if not there and ("reported no result" in why or "no tests ran" in why) else why


def reason(err):
    """Return why a test failed in one line, where the text says it plainly, else ""."""
    for pattern, said in REASONS:
        if found := re.search(pattern, err):
            return said.format(next(filter(None, found.groups()), "")) if "{}" in said else said
    return ""


def red_reasons(suite, label):
    """Return {test: reason} for the tests red without the change whose reason is plain."""
    found = {label(suite, key): reason(one["err"]) for key, one in suite.tests.items() if one["status"] == "fail"}
    return {name: said for name, said in found.items() if said}


def declared(name, texts):
    """Say whether a project file declares a package of this name."""
    spelled = re.escape(name).replace("_", "[-_]").replace(r"\-", "[-_]")
    return any(re.search(rf"""(?mi)(?:^|["'\s]){spelled}(?=$|["'\s\[=<>~!;:])""", text) for text in texts)


def errors_of(suite):
    """Return the texts of a suite's failed tests and files that did not load."""
    errors = [one["err"] for one in suite.tests.values() if one["status"] == "fail"]
    return errors + [err for run in suite.runs for err in run["loads"].values()]


def missing_package(before, after, read, tree):
    """Return {"name", "install"} for a declared package only the change's run could not find, else None.

    `read(path)`: a file's text in the copy."""
    errors, already = errors_of(after), "\n".join(errors_of(before))
    texts = [read(path) for path in MANIFESTS]
    for err in errors:
        for pattern in MISSING:
            for name in re.findall(pattern, err):
                if declared(name, texts) and name not in already:
                    install = onboard_detect.commands(tree).get("install") or {}
                    return {"name": name, "install": install.get("command", "")}
    return None


def cleaned(reasons, missing, clean):
    """Return (the reasons, the facts' missing_package entry or none) with every text cleaned by `clean`."""
    said = {clean(name)[:300]: clean(why)[:100] for name, why in reasons.items()}
    return said, {"missing_package": {key: clean(value)[:200] for key, value in missing.items()}} if missing else {}


def worth_sending(facts, rows):
    """Return the rows a fix can answer: tests that did not end without the change either are not the builder's, and
    a red test that was all the person asked for is their answer."""
    slow = (facts.get("old_tests") or {}).get("slow_before")
    answered = tuple(f"a new test is red: {row['test']}: " for row in facts.get("answers") or [])
    return [row for row in rows if not (slow and row.startswith(SLOW) or answered and row.startswith(answered))]


def hopeless(facts):
    """Say whether no fix by the builder can help: a declared package is not installed on this computer."""
    return bool(facts.get("missing_package"))
