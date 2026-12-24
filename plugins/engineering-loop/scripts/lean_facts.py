"""The facts of a lean run: what the working tree really does, taken in clean copies of it. Nothing is believed."""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from types import SimpleNamespace

import lean_facts_old as old
import lean_facts_own as own
import lean_facts_points as points
import lean_facts_scan as scan
import lean_facts_shims
import lean_facts_tree as trees
import lean_tests
import loop_paths
from gate_base import git
from loop_md import clean_text, console_replace, read_text, stop
from onboard_rules import settings_commands

TESTS = ("Unit tests", "Integration tests", "End-to-end tests")
LINT = ("Lint / format / type check",)
RED_BEFORE = "it was red before the change too"


class Copies:
    """The clean copies of one take, made when first asked for."""

    def __init__(self, ctx, commit, folder, budget, commands, shims):
        self.ctx, self.commit, self.folder = ctx, commit, folder
        self.budget, self.commands, self.shims = budget, commands, shims
        self.log, self.made, self.ran = [], {}, {}

    def tree(self, name, commit, edit=None):
        """Return the copy of that name, made of the commit and then edited."""
        if name not in self.made:
            self.made[name] = trees.copy(self.ctx.repo, commit, self.folder)
            if edit:
                edit(self.made[name])
        return self.made[name]

    def run(self, tree, command, tests=True):
        """Run one command in a copy and keep its line for the facts."""
        result = lean_tests.run(command, tree, self.shims, self.budget, tests)
        self.log.append({"line": command, "seconds": result["seconds"], "end": result["end"]})
        return result

    def suite(self, tree):
        """Run every test command in a copy, once."""
        if tree not in self.ran:
            self.ran[tree] = old.Suite([self.run(tree, command) for command in self.commands])
        return self.ran[tree]


class Before:
    """The base with the change's new tests on it, run when a point asks."""

    def __init__(self, copies, base, side):
        self.copies, self.base, self.side, self.found, self.files = copies, base, side, None, {}

    def place(self, name, paths):
        """Return a copy of the base with these test files as the change has them."""
        return self.copies.tree(name, self.base, lambda tree: [trees.put(tree, self.copies.commit, path)
                                                               for path in paths])

    def suite(self):
        """Return the runs with every new and changed test file."""
        if self.found is None:
            self.found = self.copies.suite(self.place("red", self.side))
        return self.found

    def alone(self, file):
        """Return the runs with one test file of the change, and its conftests and data."""
        if file not in self.files:
            others = [path for path in self.side if path != file and not path.endswith("conftest.py")
                      and not set(path.split("/")[:-1]) & trees.SIDE_FOLDERS]
            paths = [path for path in self.side if path not in others]
            self.files[file] = self.copies.suite(self.place(f"red-{len(self.files)}", paths))
        return self.files[file]

    def __getattr__(self, name):
        """Answer as the suite does: tests, runs, silent."""
        return getattr(self.suite(), name)


def added_lines(repo, base, commit, changed):
    """Return the words of the lines the change adds outside its tests."""
    paths = [path for path in changed if not trees.is_side(path)]
    if not paths:
        return set()
    out = git(repo, "diff", "--no-renames", "--no-ext-diff", "--no-textconv", "-U0", base, commit, "--",
              *(f":(top,literal){path}" for path in paths[:500]))
    return set(re.findall(r"[A-Za-z_]\w*", "\n".join(line[1:] for line in out.splitlines() if line.startswith("+"))))


def old_tests(copies, ctx_base, changed, now_tree):
    """Return (the facts' old_tests, the broken rows with their files, the old status of each altered file)."""
    base_tree = copies.tree("base", ctx_base)
    commands = copies.commands
    altered = sorted(path for path, kind in changed.items() if kind != "A" and trees.is_side(path))
    before = copies.suite(base_tree)
    settings = []
    probe = copies.tree("old", copies.commit, lambda tree: settings.extend(
        trees.old_tests_copy(tree, ctx_base, changed, commands)))
    own = old.needs_own_run(changed, settings)
    after = copies.suite(probe if own else now_tree())
    texts = {path: (trees.bytes_at(base_tree, ctx_base, path) or b"").decode("utf-8", "replace")
             for path in git(base_tree, "ls-files", "-z").split("\0") if path and trees.is_side(path)}
    state, why, broken, red_before, status = old.compare(before, after, altered, texts)
    facts = {"state": state, "why": why, "broken": [], "red_before": red_before, "changed": []}
    return facts, broken, {**status, **{path: "settings" for path in settings}}


def lint(copies, ctx):
    """Return the facts' lint: red only counts against the change when the base was green."""
    commands = settings_commands(ctx.settings, LINT)
    if not commands:
        return {"state": "not-run", "why": "the project has no lint command"}
    for command in commands:
        result = copies.run(copies.tree("lint", copies.commit), command, tests=False)
        if result["end"] == "time" or not result["ran"]:
            return {"state": "not-run", "why": f"`{command}`: {result['why']}"}
        if result["end"] == "fail":
            was = copies.run(copies.tree("lint-base", ctx.base), command, tests=False)
            tail = " · ".join(line.strip()[:120] for line in result["out"].splitlines()[-3:] if line.strip())
            return {"state": "fail", "why": RED_BEFORE if was["end"] != "pass" else f"`{command}`: {tail}"}
    return {"state": "pass", "why": ""}


def take(ctx):
    """Return the facts of the working tree (the contract's shape), writing no record; stop when it cannot."""
    listed, expected, request = points.read_points(ctx.run)
    if not listed:
        stop(f"{ctx.run}: points.md holds no point (P1: ...), so nothing can be said of the request")
    tree = trees.tree_id(ctx.repo, ctx.run)
    commit = trees.commit_of(ctx.repo, tree, ctx.base)
    changed = trees.changes(ctx.repo, ctx.base, commit)
    secrets, guard = scan.scans(ctx.repo, ctx.base, commit)
    packages = scan.packages(ctx.repo, ctx.base, commit, request.split("\nFiles:")[0])
    facts = {"tree": tree, "base": ctx.base, "at": int(time.time()),
             "files": {"changed": sorted(changed), "unsaid": scan.unsaid(sorted(changed), expected)},
             "secrets": secrets, "packages": packages, "guard": guard,
             "signals": scan.signals(ctx.repo, ctx.base, commit, ctx.settings, packages)}
    folder = tempfile.mkdtemp(prefix="lean-facts-")
    try:
        shims = lean_facts_shims.write_shims(os.path.join(folder, "shims"))
        copies = Copies(ctx, commit, folder, lean_tests.Budget(ctx.settings), settings_commands(ctx.settings, TESTS),
                        shims)
        before = own.digest(ctx.spec, ctx.repo, shims)
        facts.update(tested(copies, ctx, changed, listed))
        facts["commands"] = copies.log
        if own.digest(ctx.spec, ctx.repo, shims) != before:
            stop("could not check: a test changed the loop's own files")
        if facts["old_tests"]["changed"]:
            facts["signals"].append("old-test")
    finally:
        trees.unlink_dependencies(folder)
        loop_paths.rmtree(folder, ignore_errors=True)
    return facts


def tested(copies, ctx, changed, listed):
    """Return the facts that come from running: old_tests, points, lint."""
    def now_tree():
        return copies.tree("now", copies.commit)

    shown, touched = points.read_shown(ctx.run), points.read_touched(ctx.run)
    named = any(shown.get(number, ("",))[0] == "tests" for number, _ in listed) or bool(touched)
    broken, status = [], {}
    if copies.commands:
        found, broken, status = old_tests(copies, ctx.base, changed, now_tree)
    else:
        found = {"state": "not-run", "why": "the project has no test command", "broken": [], "red_before": [],
                 "changed": []}
    silent = "" if copies.commands else found["why"]
    evidence, texts = None, None
    if copies.commands:
        texts = (reader(now_tree()), reader(copies.tree("base", ctx.base)))
    if named and not silent:
        now = copies.suite(now_tree())
        silent = now.silent()
        side = sorted(path for path, kind in changed.items() if kind != "D" and trees.is_side(path))
        green = all(run["end"] == "pass" for run in copies.suite(copies.tree("base", ctx.base)).runs)
        evidence = points.Evidence(now, Before(copies, ctx.base, side), *texts,
                                   added_lines(ctx.repo, ctx.base, copies.commit, changed),
                                   [path for path, kind in changed.items() if kind == "A"],
                                   green)
    rows = points.judged(listed, shown, evidence, silent)
    kept, found["changed"] = old.excused(broken, touched, texts, evidence)
    found["broken"] = [clean_text(name)[:300] for name in kept]
    found["red_before"] = [clean_text(name)[:300] for name in found["red_before"]]
    for row in rows:
        row["why"] = clean_text(row["why"])[:600]
    if found["state"] == "fail" and not found["broken"]:
        found["state"] = "pass"
    found["files"] = [f"{path}: " + ("test runner settings changed; the old ones were used" if how == "settings"
                                     else {"pass": "its old text still passes", "fail": "its old text fails",
                                           "not-run": "its old text was not run"}[how])
                      for path, how in sorted(status.items())]
    return {"old_tests": found, "points": rows, "lint": lint(copies, ctx)}


def reader(tree):
    """Return a function giving a file's text in a copy, "" when it has none."""
    def read(path):
        where = os.path.join(tree, path)
        return read_text(where) if os.path.isfile(where) else ""
    return read


def blocking(facts, tries_left=True):
    """Return what stops the run, as lines; with no tries left, only what no pull request may carry."""
    found = [f"an old test is broken: {name}" for name in facts["old_tests"]["broken"]]
    found += [f"a secret: {line}" for line in facts["secrets"]]
    found += [f"the guard: {line.removeprefix('error: ')}" for line in facts["guard"] if line.startswith("error: ")]
    if not tries_left:
        return found
    found += [f"{point['id']} is not done: {point['why']}" for point in facts["points"] if point["state"] == "not-done"]
    found += [f"the tests did not end: `{row['line']}`" for row in facts["commands"] if row["end"] == "time"]
    if facts["lint"]["state"] == "fail" and facts["lint"]["why"] != RED_BEFORE:
        found.append(f"lint or type check is red: {facts['lint']['why']}")
    return found


def main(argv=None):
    """Take the facts of a repository by hand and print them; exit 1 when something blocks."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "run", "base", "settings"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--spec", help="the spec folder (default: the run folder's parent)")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.run):
        stop(f"{args.run} is not a run folder")
    repo = git(args.repo, "rev-parse", "--show-toplevel").strip()
    ctx = SimpleNamespace(repo=repo, run=args.run, base=git(repo, "rev-parse", "--verify", args.base).strip(),
                          settings=args.settings, flags={},
                          spec=args.spec or os.path.dirname(os.path.abspath(args.run)))
    facts = take(ctx)
    print(json.dumps(facts, indent=1))
    return 1 if blocking(facts) else 0


if __name__ == "__main__":
    sys.exit(main())
