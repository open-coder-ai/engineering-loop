"""The clean copies of one take and the runs made in them."""
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import lean_facts_lacks as lacks
import lean_facts_named as named
import lean_facts_old as old
import lean_facts_tree as trees
import lean_tests
import onboard_suites
from loop_md import read_text
from onboard_rules import settings_commands

LINT = ("Lint / format / type check",)
READ = 200_000  # signs of a test file, to see which helpers it names
RED_BEFORE = "it was red before the change too"


class Copies:
    """The clean copies of one take, made when first asked for, and what ran in them."""

    def __init__(self, ctx, commit, folder, budget, commands, shims, said):
        self.ctx, self.commit, self.folder = ctx, commit, folder
        self.budget, self.commands, self.shims, self.said = budget, commands, shims, said
        self.log, self.made, self.ran = [], {}, {}
        self.late = {}  # {command: its run} of those that did not end without the change: not run whole again
        self.hung = {}  # {command: its run} of those that did not end on the change only: not run whole again now
        self.kept = None  # the base's runs of an earlier check
        self.early = False  # a red test near the change may delay the whole suite
        self.lock = threading.Lock()
        self.build = lacks.Build(ctx.repo, ctx.settings)

    def tree(self, name, commit, edit=None):
        """Return the copy of that name, made of the commit and then edited."""
        if name not in self.made:
            self.made[name] = trees.copy(self.ctx.repo, commit, self.folder, self.commit)
            if edit:
                edit(self.made[name])
        return self.made[name]

    def run(self, tree, command, what, tests=True, one=False):
        """Run one command in a copy; one that needs ignored build output runs again once that is built there."""
        if self.build.needed:
            self.build.make(self, tree)
        result = self.once(tree, command, what, tests, one)
        result["lacks"] = self.build.lacks(result, tree)
        if result["lacks"] and self.build.make(self, tree):
            result = self.once(tree, command, what, tests, one)
            result["lacks"] = self.build.lacks(result, tree)
        return result

    def once(self, tree, command, what, tests=True, one=False):
        """Run one command in a copy, keep its line for the facts and say it was done."""
        result = lean_tests.run(command, tree, self.shims, self.budget, tests, one, self.ctx.repo)
        result["cut"] = result.get("cut") or tests and onboard_suites.stopped(tree, result)
        with self.lock:
            self.log.append({"line": command, "seconds": result["seconds"], "end": result["end"]})
            if self.said:
                self.said(f"ran {what}: {result['end']} after {result['seconds']:g} s")
        return result

    def suite(self, tree, what, commands=None):
        """Run the test commands in a copy (else these, which name single files), once."""
        key = (tree, tuple(commands or ()))
        base = tree == self.made.get("base")
        if key not in self.ran and base and not commands and self.kept:
            self.ran[key] = old.Suite(self.kept)
        if key not in self.ran:
            late = {} if commands else self.late if base else {**self.hung, **self.late}
            runs = [not_tried(late[command], command) if command in late else
                    self.run(tree, command, what, one=bool(commands)) for command in commands or self.commands]
            self.ran[key] = old.Suite(runs)
            if not commands:  # a change that hangs where the base ends is not a suite that is too long
                (self.late if base else self.hung).update({run["line"]: run for run in runs if run["end"] == "time"})
        return self.ran[key]

    def side_by_side(self, sides):
        """Run every test command in two copies at once; `sides`: [(tree, what)]."""
        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(lambda side: self.suite(*side), sides))

    def each_file(self, tree, files):
        """Return {file: the commands that run it alone}, or {} when one of them cannot be run so."""
        found = {path: self.narrowed(tree, [path]) for path in files}
        return found if all(found.values()) else {}

    def narrowed(self, tree, files):
        """Return the commands that run only these files, or [] when one command cannot be narrowed."""
        found = []
        for command in self.commands:
            found += named.commands(command, lean_tests.recipe(command, tree), files)
        return list(dict.fromkeys(found))


def not_tried(late, command):
    """Return the run of a command that was not started, the suite being too slow: ended at the limit, no result."""
    return {**late, "line": command, "seconds": 0, "ran": False, "out": "", "tests": [], "loads": {}, "read": False}


class Before:
    """The base with the change's new tests on it, run when a point asks."""

    def __init__(self, copies, base, side, narrowed):
        self.copies, self.base, self.side, self.narrowed = copies, base, side, narrowed
        self.found, self.files = None, {}

    def place(self, name, paths):
        """Return a copy of the base with these test files as the change has them."""
        return self.copies.tree(name, self.base, lambda tree: [trees.put(tree, self.copies.commit, path)
                                                               for path in paths])

    def suite(self):
        """Return the runs of every test command with every new and changed test file."""
        if self.found is None:
            what = "every test with the new ones, without the change"
            self.found = self.copies.suite(self.place("red", self.side), what)
        return self.found

    def of(self, file):
        """Return the runs that say how one file's tests do without the change."""
        if file not in self.narrowed:  # one file that does not load ends some runners before any other's test
            return self.alone(file) if any(run.get("died") for run in self.suite().runs) else self.suite()
        tree = self.place("red", self.side)
        return self.copies.suite(tree, f"the named tests of {file} without the change", self.narrowed[file])

    def without(self, file, texts):
        """Return the runs of one file on the base with these texts, {path: text}: what cannot load is out of them."""
        what = f"{file} without the change and what cannot load there"
        return self.copies.suite(self.holding(self.side, texts), what, self.narrowed.get(file))

    def holding(self, paths, texts):
        """Return a copy of the base with these test files of the change, and these texts where they are given."""
        key = (*paths, *sorted(texts.items()))
        if key not in self.files:
            self.files[key] = self.place(f"red-cut-{len(self.files)}", paths)
            for path, text in texts.items():
                with open(os.path.join(self.files[key], path), "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
        return self.files[key]

    def plain(self):
        """Return the copy of the base with its own tests."""
        return self.copies.tree("base", self.base)

    def own(self, file):
        """Return the runs of one test file, or of every one, as they stood before the change."""
        what = f"{file} as it stood before the change"
        return self.copies.suite(self.plain(), what, self.narrowed.get(file))

    def needed(self, file):
        """Return one test file of the change, its conftests, its data and the new helpers it names."""
        now, found = self.copies.tree("now", self.copies.commit), [file]
        found += [path for path in self.side if path != file and (
            path.endswith("conftest.py") or set(path.split("/")[:-1]) & trees.SIDE_FOLDERS)]
        for path in found:  # it grows: a helper may name another
            with open(os.path.join(now, path), encoding="utf-8", errors="replace") as handle:
                said = handle.read(READ)
            found += [one for one in self.side if one not in found and re.search(
                rf"(?<![\w-]){re.escape(os.path.splitext(os.path.basename(one))[0])}(?![\w-])", said)]
        return found

    def beside(self, file, texts=None):
        """Return a copy of the base with one test file of the change and what it needs; `texts`: as `holding` has."""
        return self.holding(self.needed(file), texts or {})

    def alone(self, file):
        """Return the runs with one test file of the change, and its conftests and data."""
        return self.copies.suite(self.beside(file), f"{file} without the change")

    def __getattr__(self, name):
        """Answer as the suite does: tests, runs, silent."""
        return getattr(self.suite(), name)


def no_lint(settings):
    """Say why no lint command is set: none was found, or setup saw the one it found fail and did not record it."""
    text = read_text(settings) if os.path.isfile(settings) else ""
    failed = re.search(rf"(?m)^-[ \t]*{re.escape(LINT[0])}:.*<!--.*`([^`]+)` failed", text)
    return f"`{failed.group(1)}` failed at the setup, so it is not set" if failed else "the project has no lint command"


def lint(copies, ctx):
    """Return the facts' lint: red only counts against the change when the base was green."""
    commands = settings_commands(ctx.settings, LINT)
    if not commands:
        return {"state": "not-run", "why": no_lint(ctx.settings)}
    red_before, unrun = False, ""
    for command in commands:  # every one: a new error in a later command is not hidden by an earlier red one
        result = copies.run(copies.tree("lint", copies.commit), command, "the lint", tests=False)
        if result["end"] == "time" or not result["ran"]:
            why = result["why"].removeprefix("NoShell: ").replace(f"`{command}` ", "")  # the command once
            unrun = unrun or f"`{command}`: {why}"
        elif result["end"] == "fail":
            was = copies.run(copies.tree("lint-base", ctx.base), command, "the lint without the change", tests=False)
            if was["lacks"]:
                needs = ", ".join(sorted(set(was["lacks"].values())))
                unrun = unrun or f"`{command}` needs {needs}, which git ignores and a clean copy lacks"
            elif was["end"] == "pass":
                tail = " · ".join(line.strip()[:120] for line in result["out"].splitlines()[-3:] if line.strip())
                return {"state": "fail", "why": f"`{command}`: {tail}"}
            red_before = True
    if unrun:
        return {"state": "not-run", "why": unrun, "unrun": True}  # a command is set and nothing was checked by it
    return {"state": "fail", "why": RED_BEFORE} if red_before else {"state": "pass", "why": ""}
