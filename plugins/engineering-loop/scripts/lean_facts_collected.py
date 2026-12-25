"""The test files a project keeps where no name says so (checks/): what the test command itself ran tests of."""
import ast
import os
import re

import lean_facts_red as red
import lean_facts_tree as trees
from gate_base import git
from loop_md import read_text

NAMED = re.compile(r"(?i)(?:^|[/_.-])(?:check|test|spec|verify|scenario|feature|case)s?(?=[/_.-])")  # a name for tests
# what a file that others use holds beside its tests, for the languages read by their lines
OTHERS = {".rb": re.compile(r"(?m)^(?:def\s|(?:class|module)\s+(?!.*(?:Test|Spec)))"),
          ".php": re.compile(r"(?m)^(?:function\s+(?!test)|(?:(?:final|abstract|readonly)\s+)*"
                             r"(?:class|interface|trait)\s(?!.*TestCase))"),
          ".js": re.compile(r"(?m)^\s*(?:export\s|(?:module\.)?exports\b)")}
SCRIPT = (".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def holds_test(node):
    """Say whether a class of a Python file is a test's, or a function a test or a fixture."""
    if isinstance(node, ast.ClassDef):
        return any(getattr(each, "name", "").startswith(("test", "setUp")) for each in node.body)
    return node.name.startswith(("test", "setUp", "tearDown")) or any("fixture" in ast.unparse(mark)
                                                                      for mark in node.decorator_list)


def used(path, tree):
    """Say whether another Python file of the copy imports this one."""
    name = re.escape(os.path.splitext(os.path.basename(path))[0])
    said = git(tree, "grep", "-lE", rf"^\s*(from|import)\s.*\b{name}\b", "--", "*.py", check=False) or ""
    return bool(set(said.splitlines()) - {path})


def only_tests(path, source, tree):
    """Say whether a file that ran tests is the tests' own: it holds nothing else, or its name says what it is and
    nothing else uses it. A program that carries its own tests is none."""
    end = os.path.splitext(path)[1]
    if end == ".py":
        try:
            body = ast.parse(source).body
        except (SyntaxError, ValueError, RecursionError):
            return False
        beside = [node for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and not holds_test(node)]
        started = any(isinstance(node, ast.If) and "__main__" in ast.unparse(node.test) for node in body)
        return not beside or bool(NAMED.search(path)) and not started and not used(path, tree)
    others = OTHERS.get(".js" if end in SCRIPT else end)
    return bool(others) and not others.search(source)


def said(files):
    """Return the facts' files with what this take found out: "tests", which later steps go by, and no test unasked."""
    return {"tests": sorted(trees.COLLECTED), "unsaid": [path for path in files["unsaid"]
                                                         if path not in trees.COLLECTED]}


def is_tests(facts):
    """Return the function that says whether a changed file is the tests' own, as the check found it."""
    known = set((facts.get("files") or {}).get("tests") or [])
    return lambda path: trees.is_side(path) or path in known


def files(runs, tree, changed):
    """Return the changed files these runs report tests of that are test files, though their names do not say it."""
    chains = {}
    for run in runs:
        for one in run["tests"]:
            chains.setdefault(one["file"], []).append([*one["path"], one["name"]])
    found = set()
    for path in chains:
        where = os.path.join(tree, path)
        if path in changed and not trees.is_side(path) and os.path.isfile(where):
            source = read_text(where)
            if only_tests(path, source, tree) and any(red.text_of(path, source, chain) for chain in chains[path]):
                found.add(path)
    return found
