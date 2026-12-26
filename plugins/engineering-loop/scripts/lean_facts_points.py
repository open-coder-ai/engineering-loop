"""Read points.md and shown.md, and say for each point whether its tests show it: red before, green now."""
import os

import lean_facts_cut as cutting
import lean_facts_hollow as hollow
import lean_facts_new_name as new_name
import lean_facts_red as red
import lean_kinds as kinds
from lean_facts_sheet import listed, read_points, read_shown, read_touched  # noqa: F401  (read here)
from lean_facts_titles import ABSENT, UNCHANGED, fits, matches, parts

LITTLE = "shown, but it checks little: no assertion in it uses a result of the change"
TOOLS = {".go": "go", ".rs": "cargo"}  # their results name no file of the kind
CUTS = 6  # how often what cannot load without the change is taken out of a test file, to run the rest of it


class Evidence:
    """What the runs and the two trees say, for judging one point's tests."""

    def __init__(self, now, before, texts, old_texts, names, added, green):
        """`now`, `before`: Suites on the change and on the base with the new tests; `texts`, `old_texts`: callables
        giving a file's text; `names`: words the change's code adds; `added`: files it adds.

        `green`: the base passed."""
        self.now, self.before, self.texts, self.old_texts = now, before, texts, old_texts
        self.names, self.added, self.green = names, added, green
        self.stopped = {}  # file -> why its named run says nothing
        self.changed, self.side, self.only = set(), None, False  # set by the taker; `asks`: the point names a test
        self.asks, self.notes, self.said = False, {}, ""
        self.absent = {}  # test -> the name that was missing, when nothing else was wrong without the change
        self.unread = None  # set by the taker: judges the tests of the commands that name no test

    def found(self, suite, name):
        """Return the results of one named test, or of each row of cases its title is filled in for."""
        ran = suite.tests.values()
        return [result for result in ran if matches(name, result)] or [result for result in ran if fits(name, result)]

    def beside(self, file):
        """Say whether the change touches another file of the tests: data or a helper this file may read."""
        return any(path != file and self.side(path) for path in self.changed)

    def of_unread(self, name):
        """Say whether only a runner that names no test can have run this one: none that does ran its kind of file."""
        kind = os.path.splitext(parts(name)[0])[1]
        if not self.unread or self.found(self.now, name):
            return False
        return not any(run["read"] and (kind in TOOLS and TOOLS[kind] in run["line"].split()
                                        or any(kind and one["file"].endswith(kind) for one in run["tests"]))
                       for run in self.now.runs)

    def little(self, name):
        """Return what is surely little about the named test, as the point says it, or ""."""
        file, chain = parts(name)
        body = red.text_of(file, self.texts(file), chain)
        if not body:
            return ""
        if red.checks_little(file, body):
            return LITTLE
        asked = self.notes.get(name) == kinds.ASKED  # nothing is new then: what the test imports is what it is about
        said = file.endswith(".py") and hollow.looks_at_nothing(file, self.texts(file), body, self.texts,
                                                                (lambda _: "") if asked else self.old_texts, not asked,
                                                                self.said)
        return f"shown, but {said.replace('the new code', 'the code') if asked else said}" if said else ""

    def guard(self, name):
        """Say whether the named test is seen to pass both with the change and without it."""
        file, chain = parts(name)
        if not chain or file in self.stopped:
            return False
        if self.of_unread(name):
            return name in self.unread.guards
        now = self.found(self.now, name)
        was = self.found(self.before.of(file), name) if now else []
        return bool(was) and all(result["status"] == "pass" for result in [*now, *was])

    def one(self, name):
        """Return "" when the named test shows its point, else why it does not."""
        file, chain = parts(name)
        if not chain:
            return f"{name}: name one test, as file::name"
        if file in self.stopped:
            return f"{name}: {self.stopped[file]}"
        if self.of_unread(name):
            return self.unread.one(name)
        source, old = self.texts(file), self.old_texts(file)
        body, was = (red.text_of(file, text, chain) if text else None for text in (source, old))
        results = self.found(self.now, name)
        if not source or body is None and not results:
            return f"{name}: {ABSENT}"
        if old == source and not self.beside(file):
            return f"{name}: {UNCHANGED}"
        if not results:
            return f"{name}: no such test ran" + (f" ({self.now.silent()})" if self.now.silent() else "")
        if state := next((result["status"] for result in results if result["status"] != "pass"), ""):
            return f"{name}: it does not pass now ({state})"
        own = {} if not old or body is not None and body != was else self.stood(file, name)  # {}: its text says it
        if own is None:
            return f"{name}: {UNCHANGED}"
        added = not old or body is not None and was is None or any(ident(one) not in own for one in results)
        if self.only and self.asks and added:
            self.notes[name] = kinds.ASKED
            return ""
        if file in self.changed and not self.side(file) and body is not None:
            files = kinds.sources(self.changed, self.side, file, self.texts, self.old_texts)
            why, self.notes[name] = kinds.in_file(name, files, old, body, chain)
            return why
        return self.was_red(name, file, source, body or "", own)

    def stood(self, file, name):
        """Return {test: status} of a named test as it stood before the change, None when that cannot be said."""
        suite = self.before.own(file)
        held = {ident(one): one["status"] for one in self.found(suite, name)}
        return None if not held and (suite.silent() or self.load_error(suite.runs, file)) else held

    def was_red(self, name, file, source, body, own):
        """Return "" when the test is red at the base for behaviour the change brings, else why not."""
        before = self.before.of(file)
        if results := self.found(before, name):
            return self.seen_red(name, results, own)
        silent = before.silent()
        if silent:
            return f"{name}: not run without the change ({silent})"
        return self.unloaded(before, name, file, source, body, own)

    def seen_red(self, name, results, own):
        """Judge a test by its own results at the base; `own`: how it stood, when its own text is the same. Then
        only a row of cases that is new, or that passed, is red for the change."""
        failed = [result for result in results if result["status"] == "fail"]
        fresh = [result for result in failed if own.get(ident(result), "pass") == "pass"]
        if fresh:
            missing, why, _ = self.judge(fresh[0]["err"])
            if len({tuple(result["path"]) for result in results}) > 1 and len(fresh) < len(results):
                self.notes[name] = f"{len(results)} tests have this title, {len(fresh)} of them red without the change"
            absent = [new_name.only(one["err"], self.names, self.added) for one in fresh]
            if missing and all(absent):
                self.absent[name] = absent[0]
            return "" if missing else f"{name}: red without the change, but {why}"
        if failed or own and all(ident(result) in own for result in results):
            return f"{name}: {UNCHANGED}"
        return f"{name}: passes without the change" if all(r["status"] == "pass" for r in results) else (
            f"{name}: skipped without the change")

    def judge(self, err):
        """Tell a failure at the base that misses the change's behaviour from a broken setup."""
        missing, why, wanted = red.judge(err, self.names, self.added,
                                         [path for path in self.changed if not self.side(path)])
        return missing, why, [*wanted, *red.defined(wanted, self.added, self.texts)]

    def load_error(self, runs, file):
        """Return the error with which a test file, or the package it is in, did not load, or ""."""
        stem = os.path.splitext(file)[0]
        return next((err for run in runs for where, err in run["loads"].items()
                     if where in (file, "", os.path.dirname(file)) or where.endswith("/" + file)
                     or where == stem.replace("/", ".") or stem.replace("/", ".").endswith("." + where)), "")

    def together(self, file, source):
        """Return {path: text} of the test files that load as one with this one: Go's are those of its folder."""
        beside = [path for path in self.changed if self.side(path) and path.endswith(".go") and file.endswith(".go")
                  and os.path.dirname(path) == os.path.dirname(file)]
        return {**{path: self.texts(path) for path in beside}, file: source}

    def unloaded(self, before, name, file, source, body, own):
        """Judge a test that has no result at the base: only its file's or package's load error can say why.

        What cannot load is taken out, and what then runs says what is true of this test, not of its file."""
        err, chain = self.load_error(before.runs, file), parts(name)[1]
        if not err:
            return f"{name}: did not run without the change, and nothing says why"
        missing, why, wanted = self.judge(err)
        if not missing:
            return f"{name}: its file did not load without the change: {why}"
        files, lost = self.together(file, source), list(wanted)
        for _ in range(CUTS):
            files, alone = cutting.without(file, files, err, lost, chain)
            if alone:  # the error stands in this test's own lines
                return self.lacks(name, err, wanted)
            suite = self.before.without(file, files) if files else None
            if suite and (results := self.found(suite, name)):
                return self.seen_red(name, results, own)
            err = self.load_error(suite.runs, file) if suite else ""
            if not err:
                break
            lost += self.judge(err)[2]
        if not wanted or not red.uses(body, source, wanted):
            return f"{name}: its file did not load without the change, and the test does not use what was missing"
        return self.lacks(name, err, wanted)

    def lacks(self, name, err, wanted):
        """Note that a test could not even load without the change; return "": it shows its point."""
        self.absent[name] = new_name.only(err, self.names, self.added) or (f"`{wanted[0]}`" if wanted else "a name")
        return ""


def ident(result):
    """Return what names one result among a file's."""
    return (*result["path"], result["name"])


def judged(points, shown, evidence, silent):
    """Return the facts' points. `silent`: why no test could be run at all, or ""."""
    found = []
    for number, text in points:
        kind, value = shown.get(number, ("none", ""))
        row = {"id": number, "text": text.strip(), "state": "not-shown", "tests": [], "why": ""}
        if kind == "not-done":
            row.update(state="not-done", why=value)
        elif kind == "no-test":
            row["why"] = value or "no test"
        elif kind == "none":
            row["why"] = "no test is named"
        else:
            row["tests"] = value
            if silent:
                row["why"] = silent
            else:
                evidence.asks, evidence.said = bool(kinds.ASKS_TEST.search(text)), text
                named(row, value, evidence)
        found.append(row)
    return found


def named(row, names, evidence):
    """Judge a point by the tests named under it: one that shows it is enough when every other one is a guard."""
    reasons = {name: evidence.one(name) for name in names}
    showing = [name for name in names if not reasons[name]]
    guards = [name for name in names if reasons[name] and evidence.guard(name)]
    if not showing or len(showing) + len(guards) < len(reasons):
        row["why"] = "; ".join(filter(None, reasons.values()))
        return
    absent = [evidence.absent.get(name) for name in showing]
    notes = [new_name.SAID.format(absent[0])] if all(absent) else []
    notes += dict.fromkeys(filter(None, map(evidence.notes.get, showing)))
    little = list(map(evidence.little, showing))  # said when every showing test has some
    notes += little[:1] if all(little) else []
    row.update({"little": True} if all(little) else {})
    notes += [f"also passes without the change: {', '.join(guards)}"] if guards else []
    files = evidence.unread.files if evidence.unread else {}
    row.update(state="shown", tests=list(dict.fromkeys(files.get(name, name) for name in showing)),
               why="; ".join(notes))
    if all(name in files for name in showing):
        row["by"] = "file"
    elif all(absent):
        row["by"] = new_name.NEW_CODE
