"""The old tests, as they stood at the base: run them on the change and say which no longer pass."""
import os
import re

import lean_facts_points as points
import lean_facts_red as red
from check_sizing import is_test
from lean_facts_tree import is_side

ORDER = {"pass": 0, "skip": 1, "fail": 2}


class Suite:
    """The test commands' runs in one copy."""

    def __init__(self, runs):
        self.runs = runs
        self.tests = {}
        for number, run in enumerate(runs):
            for one in run["tests"]:
                key = (number, one["file"], "::".join([*one["path"], one["name"]]))
                if key not in self.tests or ORDER[one["status"]] > ORDER[self.tests[key]["status"]]:
                    self.tests[key] = one

    def silent(self):
        """Return why these runs say nothing of the tests, or ""."""
        if not self.runs:
            return "the project has no test command"
        for run in self.runs:
            if run["end"] == "time" or not run["ran"]:
                return f"`{run['line']}`: {run['why']}"
        return ""

    def statuses(self):
        """Return {key: status}; an unread command is one entry, by its own end."""
        found = {key: one["status"] for key, one in self.tests.items()}
        for number, run in enumerate(self.runs):
            if not run["read"]:
                found[(number, "", "")] = "pass" if run["end"] == "pass" else "fail"
            elif run["end"] == "fail" and run["why"].startswith("exit "):
                found[(number, "", "(exit code)")] = "fail"
            elif run["read"]:
                found[(number, "", "(exit code)")] = "pass"
        return found


def label(suite, key):
    """Return a test as facts name it."""
    number, file, name = key
    if not name or name == "(exit code)":
        return f"`{suite.runs[number]['line']}`"
    return f"{file}::{name}" if file else name


def file_of(key, tests_at_base):
    """Return the files of the base that can hold a test: its own file, or (go, cargo) by the name it defines."""
    _, file, name = key
    if file.endswith((".py", ".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx", ".mts", ".cts", ".rs")):
        return [path for path in tests_at_base if path == file or path.endswith("/" + file)]
    function = re.escape(name.split("::")[0])
    return [path for path, text in tests_at_base.items() if (not file or os.path.dirname(path) == file)
            and re.search(rf"\b(?:func|fn)\s+{function}\b", text)]


def compare(base, after, altered, texts):
    """Compare the old tests at the base and on the change.

    `altered`: test-side files the change modified or removed; `texts`: {path: text at the base} of the test files.
    Returns (state, why, broken [(label, files)], red_before [label], {altered path: pass, fail or not-run}).
    """
    why = base.silent()
    if why:
        return "not-run", why, [], [], {path: "not-run" for path in altered}
    before = base.statuses()
    red_before = sorted({label(base, key) for key, status in before.items()
                         if status == "fail" and key[2] != "(exit code)"})
    if any(run["end"] == "time" for run in after.runs):
        why = next(f"`{run['line']}`: {run['why']}" for run in after.runs if run["end"] == "time")
        return "not-run", why, [], red_before, {path: "not-run" for path in altered}
    now = after.statuses()
    broken = [(label(base, key), file_of(key, texts) if key[2] and key[2] != "(exit code)" else [])
              for key, status in before.items() if status == "pass" and now.get(key) != "pass"]
    quiet = [run for run, was in zip(after.runs, base.runs) if not run["ran"] and was["ran"]]
    broken += [(f"`{run['line']}`: {run['why']}", []) for run in quiet]
    old = {}
    for path in altered:
        hit = any(path in files for _, files in broken) or any(path in name for name in after_loads(after))
        unread = any(not run["read"] and run["end"] != "pass" for run in after.runs)
        data = bool(broken) and not is_test(path)  # data or a conftest: which test it feeds is not known
        old[path] = "fail" if hit or unread or data else "pass"
    ran = any(status != "skip" for status in before.values())
    if not ran:
        return "not-run", "no tests ran", broken, red_before, old
    return "fail" if broken else "pass", "", broken, red_before, old


def after_loads(suite):
    """Return the files and modules that did not load."""
    return [name.replace(".", "/") + ".py" if "/" not in name and "." in name else name
            for run in suite.runs for name in run["loads"]]


def needs_own_run(changed, settings):
    """Say whether the old tests differ from the tree's: a test or runner file was altered, or a conftest added."""
    return bool(settings) or any(is_side(path) and (kind != "A" or path.endswith("conftest.py"))
                                 for path, kind in changed.items())


def named_change(name, how, path, chain, texts, evidence):
    """Say whether the change did to exactly this old test what shown.md says it did."""
    now, old = texts[0](path), texts[1](path)
    was = red.text_of(path, old, chain) if old else None
    body = red.text_of(path, now, chain) if now else None
    if was is None:
        return False
    if how == "removed":
        return body is None
    return body is not None and body != was and evidence is not None and not evidence.one(name)


def excused(broken, touched, texts, evidence):
    """Split the broken old tests: (those still broken, those the change altered or removed and shown.md names).

    `texts`: two callables giving a file's text, in the tree and at the base.
    """
    kept, said = [], []
    for label, files in broken:
        file, chain = points.parts(label)
        rows = [(path, {"file": path, "path": chain[:-1], "name": chain[-1]}) for path in files or [file] if chain]
        hit = next(({"test": label, "how": how, "point": number} for number, how, name in touched
                    for path, row in rows if points.matches(name, row)
                    and named_change(name, how, path, chain, texts, evidence)), None)
        if hit:
            said.append(hit)
        else:
            kept.append(label)
    return kept, said
