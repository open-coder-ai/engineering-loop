"""An old test removed, emptied, skipped or changed in what it expects, though no words of the request ask."""
import os
import re

import lean_facts_points as points
import lean_facts_same as same
import lean_facts_tests as read
from check_sizing import is_test
from gate_base import git

TESTS = r"\b(?:tests?|specs?|assertions?|expectations?|test\s+cases?)\b"
FILLER = r"(?:(?!(?:and|add|write|so|then|but|that|until|while)\b)[\w'`./()-]+[\s,]+)"
OUT = r"remov|delet|drop|replac|rewrit|merg|consolidat|clean[\s-]*up|get\s+rid\s+of"
OFF = r"skip|disabl|mut|quarantin|mark"
EDIT = r"chang|updat|adjust|edit|loosen|relax|weaken|simplif|renam|mov|fix"
STALE = r"(?:obsolete|outdated|stale|useless|flaky)"
# the words that ask for each way a test can ask less: "fix the test" asks for no skip and no removal
WORDS = {"removed": (OUT, STALE), "emptied": (OUT, STALE), "skipped": (OFF, STALE),
         "changed": (f"{OUT}|{EDIT}", rf"(?:wrong|{STALE}|should\s+(?:now\s+)?expect)")}
WORDS["weakened"] = WORDS["changed"]
ENDS = r"(?:e|es|ed|ing|s|ped|ping|y|ies)?\b"
NOT = re.compile(r"(?i)\b(?:don'?t|do\s+not|never|without|not|no)\b(?![^,;:]*\bbut\b)[^,;:]{0,30}$")
REVERT = re.compile(r"(?i)^\W*(?:revert|roll\s+back|back\s+out)\b")  # what came with it goes
READ = 450_000  # characters of old and new test files read in full for one change; past it, their names alone
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+|;")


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
        if how in ("removed", "changed", "weakened") and REVERT.search(sentence):
            return True
        found = [one.start() for one in re.finditer(generic, sentence)]
        if any(re.search(rf"(?<![\w-]){re.escape(one)}(?![\w-])", sentence) for one in names):
            found += [one.start() for one in re.finditer(rf"(?i){verb}|\b{said}\b", sentence)]
        if any(not NOT.search(sentence[:start]) for start in found):
            return True
    return False


def unasked(repo, base, commit, changed, old_tests, words):
    """Return [{"test", "how"}]: old tests that ask less on the change, that no words ask for and no run speaks of.

    "removed", "emptied" and "skipped" have nothing in their place, "weakened" surely has less: these wait for the
    person; "changed" is a reader's.

    `changed`: {path: A, M or D}. A test whose old text fails is in `old_tests` already, broken or changed to fit.
    """
    before, after, left, long = {}, {}, READ, []
    for path, kind in changed.items():
        if not (is_test(path) or path.endswith(".rs")):
            continue
        texts = [git(repo, "show", f"{rev}:{path}", check=False) or "" if there else ""
                 for rev, there in ((base, kind != "A"), (commit, kind != "D"))]
        full = sum(map(len, texts)) <= left
        left -= sum(map(len, texts)) if full else 0
        reader = read.tests_of if full else read.names_of
        long += [path] if not full and kind == "M" and texts[0] != texts[1] else []
        for held, text in zip((before, after), texts):
            tests = reader(path, text) if text else {}
            if tests is None:  # a text that cannot be read says nothing
                break
            held[path] = tests
        else:
            continue
        before.pop(path, None)
    spoken = [*old_tests.get("broken", []), *(row["test"] for row in old_tests.get("changed", []))]
    spoken = [re.sub(r"\[.*\]$", "", name) for name in spoken]  # one row of a table speaks for its test
    found = same.compared(before, after)
    rows = [{"test": path, "how": "changed"} for path in long  # too long to read: the second reader looks
            if not any(name.split("::")[0] == path for name in spoken)]
    for path, chain, how in found:
        parts = chain.split("::")
        result = {"file": path, "path": parts[:-1], "name": parts[-1]}
        if not any(points.matches(name, result) for name in spoken) and not asked(words, path, chain, how):
            rows.append({"test": f"{path}::{chain}", "how": how})
    return rows
