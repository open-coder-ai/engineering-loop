"""Read points.md and shown.md, and say for each point whether its tests show it: red before, green now."""
import os
import re

import lean_facts_hollow as hollow
import lean_facts_red as red
import lean_kinds as kinds
from loop_md import read_text

POINT = re.compile(r"(?m)^(P\d+):[ \t]*(.*)$")


def read_points(run):
    """Return (the request's points [(id, text)], the Files line, the whole text) of points.md."""
    path = os.path.join(run, "points.md")
    text = read_text(path) if os.path.isfile(path) else ""
    files = re.search(r"(?m)^Files:[ \t]*(.*)$", text)
    return list(dict(POINT.findall(text)).items()), files.group(1) if files else "", text


LITTLE = "shown, but it checks little: no assertion in it uses a result of the change"
MORE = re.compile(r";\s*(changes|removes):")


def listed(value):
    """Return the test names of a comma-separated list; a comma inside [parameters] is part of the name."""
    names = [one.strip(" `").replace("\\", "/") for one in re.split(r",(?![^\[]*\])", value)]
    return [one for one in names if one]


def read_touched(run):
    """Return the old tests shown.md names under a point: [(point, "altered" or "removed", name)]."""
    path, found = os.path.join(run, "shown.md"), []
    for number, value in POINT.findall(read_text(path) if os.path.isfile(path) else ""):
        pieces = MORE.split(value)
        for word, names in zip(pieces[1::2], pieces[2::2]):
            found += [(number, {"changes": "altered", "removes": "removed"}[word], name) for name in listed(names)]
    return found


def read_shown(run):
    """Return {id: (kind, value)}: ("tests", [names]), ("not-done", why) or ("no-test", why)."""
    path, found = os.path.join(run, "shown.md"), {}
    for number, value in POINT.findall(read_text(path) if os.path.isfile(path) else ""):
        value = MORE.split(value)[0].strip(" ;")
        if said := re.match(r"(?i)not[ -]done\b:?\s*(.*)", value):
            found[number] = ("not-done", said.group(1))
        elif said := re.match(r"(?i)no[ -]test\b:?\s*(.*)", value):
            found[number] = ("no-test", said.group(1))
        else:
            found[number] = ("tests", listed(value)) if value else ("none", [])
    return found


def parts(name):
    """Return (file, chain) of a test named as file::name."""
    file, _, rest = name.partition("::")
    return file.removeprefix("./"), rest.split("::") if rest else []


def matches(name, result):
    """Say whether a runner's result is the test a point names."""
    file, chain = parts(name)
    if not chain:
        return False
    where = result["file"]
    if where.endswith((".py", ".rs", ".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx", ".mts", ".cts")):
        same = where == file or where.endswith("/" + file) or file.endswith("/" + where)
    else:  # go names the package folder, cargo's unit tests nothing
        same = not where or os.path.dirname(file) == where
    ran = [*result["path"], result["name"]]
    if "[" not in chain[-1]:
        ran = [*ran[:-1], re.sub(r"\[.*\]$", "", ran[-1])]
    wanted = [piece for part in chain for piece in (part.split("/") if file.endswith(".go") else [part])]
    return same and (ran[-len(wanted):] == wanted or " ".join(ran).endswith(" ".join(wanted)))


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
        self.asks, self.notes = False, {}

    def found(self, suite, name):
        """Return the results of one named test."""
        return [result for result in suite.tests.values() if matches(name, result)]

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
                                                                (lambda _: "") if asked else self.old_texts)
        return f"shown, but {said.replace('the new code', 'the code') if asked else said}" if said else ""

    def guard(self, name):
        """Say whether the named test is seen to pass both with the change and without it."""
        file, chain = parts(name)
        if not chain or file in self.stopped:
            return False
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
        source = self.texts(file)
        body = red.text_of(file, source, chain) if source else None
        if body is None:
            return f"{name}: there is no such test in the tree"
        old = self.old_texts(file)
        if old and red.text_of(file, old, chain) == body:
            return f"{name}: the test is not new or changed"
        results = self.found(self.now, name)
        if not results:
            return f"{name}: no such test ran"
        if any(result["status"] != "pass" for result in results):
            return f"{name}: it does not pass now ({results[0]['status']})"
        if self.only and self.asks and not (old and red.text_of(file, old, chain) is not None):
            self.notes[name] = kinds.ASKED
            return ""
        if file in self.changed and not self.side(file):
            files = kinds.sources(self.changed, self.side, file, self.texts, self.old_texts)
            why, self.notes[name] = kinds.in_file(name, files, old, body, chain)
            return why
        return self.was_red(name, file, source, body)

    def was_red(self, name, file, source, body):
        """Return "" when the test is red at the base for behaviour the change brings, else why not."""
        before = self.before.of(file)
        silent = before.silent()
        if silent:
            return f"{name}: not run without the change ({silent})"
        results = self.found(before, name)
        failed = [result for result in results if result["status"] == "fail"]
        if failed:
            missing, why, _ = red.judge(failed[0]["err"], self.names, self.added)
            return "" if missing else f"{name}: red without the change, but {why}"
        if results:
            return f"{name}: passes without the change" if all(r["status"] == "pass" for r in results) else (
                f"{name}: skipped without the change")
        return self.unloaded(before, name, file, source, body)

    def unloaded(self, before, name, file, source, body):
        """Judge a test that has no result at the base: only its file's or package's load error can say why."""
        stem = os.path.splitext(file)[0]
        errors = [err for run in before.runs for where, err in run["loads"].items()
                  if where in (file, "", os.path.dirname(file)) or where.endswith("/" + file)
                  or where == stem.replace("/", ".") or stem.replace("/", ".").endswith("." + where)]
        if not errors:
            return f"{name}: did not run without the change, and nothing says why"
        missing, why, wanted = red.judge(errors[0], self.names, self.added)
        if not missing:
            return f"{name}: its file did not load without the change: {why}"
        if not wanted or not red.uses(body, source, wanted):
            return f"{name}: its file did not load without the change, and the test does not use what was missing"
        return ""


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
            elif not evidence.stopped and evidence.now.runs and all(not run["read"] for run in evidence.now.runs):
                whole(row, value, evidence)
            else:
                evidence.asks = bool(kinds.ASKS_TEST.search(text))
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
    notes = list(dict.fromkeys(filter(None, map(evidence.notes.get, showing))))
    little = list(map(evidence.little, showing))  # said when every showing test has some
    notes += little[:1] if all(little) else []
    notes += [f"also passes without the change: {', '.join(guards)}"] if guards else []
    row.update(state="shown", tests=showing, why="; ".join(notes))


def whole(row, names, evidence):
    """Judge a point whose runner names no single test: its files as a whole, and only that is said."""
    files = sorted({parts(name)[0] for name in names})
    row["tests"] = files
    why = []
    for file in files:
        source = evidence.texts(file)
        if not source or evidence.old_texts(file) == source:
            why.append(f"{file}: not a new or changed test file")
        elif any(run["end"] != "pass" for run in evidence.now.runs):
            why.append(f"{file}: the tests are not green now")
        elif not evidence.green:
            why.append(f"{file}: the tests were not green before the change, so a red run shows nothing")
        elif evidence.before.silent():
            why.append(f"{file}: not run without the change ({evidence.before.silent()})")
        elif all(run["end"] == "pass" for run in evidence.before.alone(file).runs):
            why.append(f"{file}: the tests pass without the change")
        else:
            missing, broken, _ = red.judge("\n".join(run["out"] for run in evidence.before.alone(file).runs),
                                           evidence.names, evidence.added)
            if not missing:
                why.append(f"{file}: red without the change, but {broken}")
    row.update(state="not-shown" if why else "shown",
               why="; ".join(why) or "by the whole file: the runner names no single test")
