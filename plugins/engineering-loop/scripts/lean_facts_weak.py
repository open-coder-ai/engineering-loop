"""An old test removed, emptied, skipped or changed in what it expects, though nobody asked: the person's to say."""
import collections
import os
import re

import lean_facts_points as points
import lean_facts_tests as read
from check_sizing import is_test
from gate_base import git

STRONGER = {"expect toEqual": ("expect toStrictEqual", "expect toBe")}
LOOSE = ("true", "notnone", "isa", "in", "expect toBeTruthy", "expect toBeDefined", "expect toContain",
         "expect toMatch", "expect not.toBeNull", "expect not.toBeUndefined")

TESTS = r"\b(?:tests?|specs?|assertions?|expectations?|test\s+cases?)\b"
FILLER = r"(?:(?!(?:and|add|write|so|then|but|that|until|while)\b)[\w'`./()-]+[\s,]+)"
OUT = r"remov|delet|drop|replac|rewrit|merg|consolidat|clean\s+up|get\s+rid\s+of"
OFF = r"skip|disabl|mut|quarantin|mark"
EDIT = r"chang|updat|adjust|edit|loosen|relax|weaken|simplif|renam|mov|fix"
STALE = r"(?:obsolete|outdated|stale|useless|flaky)"
# the words that ask for each way a test can ask less: "fix the test" asks for no skip and no removal
WORDS = {"removed": (OUT, STALE), "emptied": (OUT, STALE), "skipped": (OFF, STALE),
         "changed": (f"{OUT}|{EDIT}", rf"(?:wrong|{STALE}|should\s+(?:now\s+)?expect)")}
ENDS = r"(?:e|es|ed|ing|s|ped|ping|y|ies)?\b"
NOT = re.compile(r"(?i)\b(?:don'?t|do\s+not|never|without|not|no)\b(?![^,;:]*\bbut\b)[^,;:]{0,30}$")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+|;")


def covers(old, new):
    """Say whether a new check asks all that an old one asked."""
    if old == new:
        return True
    if old[0] == "almost":
        return new == ("eq", *old[1:])
    if new[0] in STRONGER.get(old[0], ()):
        return old[1:] == new[1:]
    if old[0] not in LOOSE:
        return False
    if old[0].startswith("expect "):
        return new[0] in ("expect toBe", "expect toEqual", "expect toStrictEqual") and new[1] == old[1]
    return new[0] == "eq" and old[1] in new[1:]


def verdict(old, new):
    """Return how the new text asks less than the old test did, or ""."""
    if new.skips - old.skips:
        return "skipped"
    if old.checks and not new.checks:
        return "emptied"
    if not old.checks:  # it only runs the code: a body that no longer does anything is empty
        return "emptied" if old.body != new.body and len(new.body) < len(old.body) / 3 else ""
    left = collections.Counter(new.checks)
    for check in sorted(old.checks, key=lambda one: one not in left):  # the same ones first
        found = check if left[check] > 0 else next((one for one in left if left[one] > 0 and covers(check, one)), None)
        if found is None:
            return "changed"
        left[found] -= 1
    return ""


def compared(before, after):
    """Return [(path, chain, how)] of the old tests that ask less now; `before`, `after`: {path: {chain: Test}}."""
    fresh = [(path, chain, test) for path, tests in after.items() for chain, test in tests.items()
             if before.get(path, {}).get(chain) is None]
    found = []
    for path, tests in before.items():
        for chain, old in tests.items():
            new = after.get(path, {}).get(chain)
            if new is not None:
                how = verdict(old, new)
            else:  # moved, renamed, or gone
                named = [test for _, _, test in fresh if test.chain[-1] == old.chain[-1]]
                alike = [test for _, _, test in fresh if test.body == old.body or old.checks]
                if any(not verdict(old, test) for test in named + alike):
                    continue
                how = verdict(old, named[0]) if named else "removed"
            if how:
                found.append((path, chain, how))
    return found


def asked(words, path, chain, how):
    """Say whether the person's words ask for this old test to ask less in this way."""
    verbs, said = WORDS[how]
    verb = rf"\b(?:{verbs}){ENDS}"
    generic = (rf"(?i){verb}[\s:]+{FILLER}{{0,4}}?{TESTS}|{verb}.*\b(?:and|with)\s+(?:its|their)\s+{TESTS}"
               rf"|{TESTS}[^.;]{{0,60}}?\b(?:(?:is|are)\s+)?{said}\b")
    name = re.sub(r"\[.*\]$", "", chain.split("::")[-1])
    names = [os.path.basename(path), os.path.splitext(os.path.basename(path))[0]]
    names += [name] if len(name) >= 8 or "_" in name else []
    for sentence in SENTENCE.split(words):
        found = [one.start() for one in re.finditer(generic, sentence)]
        if any(re.search(rf"(?<![\w-]){re.escape(one)}(?![\w-])", sentence) for one in names):
            found += [one.start() for one in re.finditer(rf"(?i){verb}|\b{said}\b", sentence)]
        if any(not NOT.search(sentence[:start]) for start in found):
            return True
    return False


def unasked(repo, base, commit, changed, old_tests, words):
    """Return [{"test", "how"}]: old tests that ask less on the change, that no words ask for and no run speaks of.

    `changed`: {path: A, M or D}. A test whose old text fails is in `old_tests` already, broken or changed to fit.
    """
    before, after = {}, {}
    for path, kind in changed.items():
        if not (is_test(path) or path.endswith(".rs")):
            continue
        for held, rev, there in ((before, base, kind != "A"), (after, commit, kind != "D")):
            text = git(repo, "show", f"{rev}:{path}", check=False) if there else ""
            tests = read.tests_of(path, text) if text else {}
            if tests is None:  # a text that cannot be read says nothing
                break
            held[path] = tests
        else:
            continue
        before.pop(path, None)
    spoken = [*old_tests.get("broken", []), *(row["test"] for row in old_tests.get("changed", []))]
    spoken = [re.sub(r"\[.*\]$", "", name) for name in spoken]  # one row of a table speaks for its test
    rows = []
    for path, chain, how in compared(before, after):
        parts = chain.split("::")
        result = {"file": path, "path": parts[:-1], "name": parts[-1]}
        if not any(points.matches(name, result) for name in spoken) and not asked(words, path, chain, how):
            rows.append({"test": f"{path}::{chain}", "how": how})
    return rows
