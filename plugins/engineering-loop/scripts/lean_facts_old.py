"""The old tests, as they stood at the base: run them on the change and say which no longer pass."""
import os
import re

import lean_facts_points as points
import lean_facts_reach as reach
import lean_facts_red as red
import lean_kinds as kinds
import lean_facts_printed as printed
from check_sizing import is_test
from lean_facts_tree import COLLECTED, is_side

CUT = "stops at the first failure, so not every test ran"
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
    if file.endswith((".py", ".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx", ".mts", ".cts", ".rs", ".rb", ".php")):
        return [path for path in tests_at_base if path == file or path.endswith("/" + file)]
    function = re.escape(name.split("::")[0])
    return [path for path, text in tests_at_base.items() if (not file or os.path.dirname(path) == file)
            and re.search(rf"\b(?:func|fn)\s+{function}\b", text)]


def reached(run, file):
    """Say whether a run got to a test file: it reported a test or an error of it, or it ended as a whole."""
    places = {file, file[:-3].replace("/", ".")}
    return bool(run.get("died") or "" in run["loads"] or not run["ran"]
                or any(one["file"] == file for one in run["tests"])
                or any(name in places or f"/{file}".endswith(f"/{name}") for name in run["loads"]))


def without_lost(broken, after):
    """Leave out the tests a command did not get to, as a make that stops at its first red line does: (the keys still
    broken, what was not reached). One that broke is left; with none, a test that is gone counts as broken."""
    lost = [key for key in broken if key[2] not in ("", "(exit code)") and not reached(after.runs[key[0]], key[1])]
    red = {key[0] for key in broken if key not in lost and key[2]}
    lost = [key for key in lost if key[0] in red]
    if not lost:
        return broken, ""
    lines = ", ".join(dict.fromkeys(f"`{after.runs[key[0]]['line']}`" for key in lost))
    tests = "1 old test after it was" if len(lost) == 1 else f"{len(lost)} old tests after it were"
    return [key for key in broken if key not in lost], f"{lines} ended at the first failure: {tests} not run"


def compare(base, after, texts):
    """Compare the old tests at the base and on the change; `texts`: {path: text at the base} of the test files.

    Returns (state, why, broken [(label, files)], red_before [label]).
    """
    elsewhere = next((run["why"] for run in [*base.runs, *after.runs] if run.get("outside")), "")
    why = elsewhere or base.silent()
    if why:
        return "not-run", why if elsewhere else kinds.before_words(why, texts), [], []
    before = base.statuses()
    red_before = sorted({label(base, key) for key, status in before.items()
                         if status == "fail" and key[2] not in ("", "(exit code)")}
                        | {name for run in base.runs if not run["read"] and run["end"] != "pass"
                           for name in printed.red_names(run)}
                        | {name or f"`{run['line']}`" for run in base.runs for name in run["loads"]})
    if any(run["end"] == "time" for run in after.runs):
        why = next(f"`{run['line']}`: {run['why']}" for run in after.runs if run["end"] == "time")
        now = after.statuses()
        seen = [(label(base, key), file_of(key, texts)) for key, status in before.items()
                if status == "pass" and now.get(key) == "fail" and key[2] not in ("", "(exit code)")]
        return "fail" if seen else "not-run", why, seen, red_before
    now = after.statuses()
    plain = {number: printed.compared(was, run) for number, (was, run) in enumerate(zip(base.runs, after.runs))
             if not was["read"] and not run["read"]}  # the passing tests of these have no name
    keys, unreached = without_lost([key for key, status in before.items() if status == "pass" and now.get(key) != "pass"
                                    and not (key[0] in plain and not key[2])], after)
    broken = [(label(base, key), file_of(key, texts) if key[2] and key[2] != "(exit code)" else []) for key in keys]
    broken += [(name, []) for names, _, _ in plain.values() for name in names]
    quiet = [run for run, was in zip(after.runs, base.runs) if not run["ran"] and was["ran"]]
    broken += [(f"`{run['line']}`: {run['why']}", []) for run in quiet]
    ran = [status for key, status in before.items() if key[2] != "(exit code)" and status != "skip"
           and key[0] not in plain] + ["pass" if passed else "fail" for _, _, passed in plain.values()]
    blind = next((why for _, why, _ in plain.values() if why), "")
    if blind and not broken:
        return "not-run", blind, broken, red_before
    if "pass" not in ran:
        why = "no test passed before the change" if ran else kinds.before_words("no tests ran", texts)
        return "not-run", why, broken, red_before
    stopped = next((run["line"] for run in [*base.runs, *after.runs] if run.get("cut")), "")
    if stopped and not broken:
        return "not-run", f"`{stopped}` {CUT}", broken, red_before
    return "fail" if broken else "pass", unreached, broken, red_before


def file_notes(changed, settings, broken, state, after):
    """Return a line for each test-side file the change altered or removed, and each changed runner setting."""
    loads = {name for run in after.runs for name in run["loads"]}
    unread = any(not run["read"] and run["end"] != "pass" for run in after.runs)
    notes = {path: "test runner settings changed; the old ones were used" for path in settings}
    for path, kind in changed.items():
        if path in notes or kind == "A" or not is_side(path):
            continue
        hit = any(path in files for _, files in broken) or bool(loads & {path, path[:-3].replace("/", ".")})
        # data or a conftest: which test it feeds is not known
        data = bool(broken) and not is_test(path) and path not in COLLECTED
        notes[path] = "its old text was not run" if state == "not-run" else (
            "its old text fails" if hit or unread or data else "its old text still passes")
    return [f"{path}: {note}" for path, note in sorted(notes.items())]


def needs_own_run(changed, settings):
    """Say whether the old tests differ from the tree's: a test or runner file was altered, or a conftest added."""
    return bool(settings) or any(is_side(path) and (kind != "A" or path.endswith("conftest.py"))
                                 for path, kind in changed.items())


def named_change(name, how, path, chain, texts, evidence):
    """Return how the change did to exactly this old test what shown.md says it did: "" when it did not."""
    now, old = texts[0](path), texts[1](path)
    was = red.text_of(path, old, chain) if old else None
    body = red.text_of(path, now, chain) if now else None
    if was is None:
        return ""
    if how == "removed":
        return "changed" if body is None else ""
    if evidence is None:
        return ""
    if body is not None and body != was and not evidence.one(name):
        return "changed"
    return reach.excuses(name, path, chain, texts, evidence)


def excused(broken, touched, texts, evidence):
    """Split the broken old tests: (those still broken, those the change altered or removed and shown.md names).

    `texts`: two callables giving a file's text, in the tree and at the base.
    """
    kept, said = [], []
    for label, files in broken:
        file, chain = points.parts(label)
        rows = [(path, {"file": path, "path": chain[:-1], "name": chain[-1]}) for path in files or [file] if chain]
        hit = next(({"test": label, "how": how, "point": number, **({"same": True} if done == "same" else {})}
                    for number, how, name in touched for path, row in rows if points.matches(name, row)
                    for done in [named_change(name, how, path, chain, texts, evidence)] if done), None)
        if hit:
            said.append(hit)
        else:
            kept.append(label)
    return kept, said
