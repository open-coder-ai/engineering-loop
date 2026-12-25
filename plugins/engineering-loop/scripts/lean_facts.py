"""The facts of a lean run: what the working tree really does, taken in clean copies of it. Nothing is believed."""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from types import SimpleNamespace

import lean_asked
import lean_facts_near as near
import lean_facts_new as new
import lean_facts_old as old
import lean_facts_origin as origin
import lean_facts_own as own
import lean_facts_points as points
import lean_facts_scan as scan
import lean_facts_shims
import lean_modules
import lean_facts_tree as trees
import lean_kinds as kinds
import lean_new_packages
import lean_tests
import loop_paths
from gate_base import git
from lean_facts_run import RED_BEFORE, Before, Copies, lint
from loop_md import clean_text, console_replace, read_text, stop
from onboard_rules import settings_commands

TESTS = ("Unit tests", "Integration tests", "End-to-end tests")


def old_tests(copies, base, changed, now_tree, endless):
    """Return (the facts' old_tests, the broken rows with their files), the two sides run at once."""
    base_tree = copies.tree("base", base)
    settings = []
    probe = copies.tree("old", copies.commit, lambda tree: settings.extend(
        trees.old_tests_copy(tree, base, changed, copies.commands)))
    other = probe if endless or old.needs_own_run(changed, settings) else now_tree()  # no endless new test
    texts = {path: (trees.bytes_at(base_tree, base, path) or b"").decode("utf-8", "replace")
             for path in git(base_tree, "ls-files", "-z").split("\0") if path and trees.is_side(path)}
    before, after = copies.side_by_side([(base_tree, "the old tests without the change"),
                                         (other, "the old tests on the change")])
    state, why, broken, red_before = old.compare(before, after, texts)
    ended = all(run["end"] != "time" for run in [*before.runs, *after.runs])
    slow_before = any(run["end"] == "time" for run in before.runs)
    if ended and red_before:  # two runs at once can clash (a port, a database): a red side is run again alone
        before = copies.suite(copies.tree("base-again", base), "the old tests without the change, alone")
    if ended and (broken or state == "not-run"):
        again = copies.tree("old-again", copies.commit, lambda tree: trees.old_tests_copy(
            tree, base, changed, copies.commands))
        after = copies.suite(again, "the old tests on the change, alone")
    if ended and (red_before or broken or state == "not-run"):
        state, why, broken, red_before = old.compare(before, after, texts)
    alone, unended = [], False
    if any(run["end"] == "time" for run in [*before.runs, *after.runs]):  # the files near the change, alone
        alone, broken, red_before = near.beside(copies, changed, texts, (base_tree, probe), (before, after),
                                                (broken, red_before))
        state, unended = "fail" if broken else "not-run", True
    facts = {"state": state, "why": why, "broken": [], "red_before": red_before, "changed": [],
             "alone": alone, "unended": unended, "settings": sorted(settings), "slow_before": slow_before,
             "files": old.file_notes(changed, settings, broken, state, after),
             "missing": origin.missing(copies.ctx.repo, base_tree),
             "reasons": kinds.red_reasons(before, old.label), "package": None}
    if broken or state != "pass":
        facts["package"] = kinds.missing_package(before, after, reader(probe), probe)
    return facts, broken


def take(ctx, said=None):
    """Return the facts of the working tree, writing no record; `said(text)` hears of each run that ended.

    `ctx.earlier`: the run's last facts, which may say the suite did not end."""
    listed, expected, request = points.read_points(ctx.run)
    if not listed:
        stop(f"{ctx.run}: points.md holds no point (P1: ...), so nothing can be said of the request")
    base = trees.present_base(ctx.repo, ctx.base, getattr(ctx, "default", "main"))
    if git(ctx.repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False) is None:
        stop(f"the commit this run started from ({base[:12]}) is not in this clone: run "
             "`git fetch --unshallow origin`, then the same command again")
    ctx = SimpleNamespace(**{**vars(ctx), "base": base})
    tree = trees.tree_id(ctx.repo, ctx.run)
    commit = trees.commit_of(ctx.repo, tree, ctx.base)
    changed = trees.changes(ctx.repo, ctx.base, commit)
    secrets, guard = scan.scans(ctx.repo, ctx.base, commit)
    found = lean_new_packages.find(ctx.repo, ctx.base, commit)
    packages = scan.packages(found, request.split("\nFiles:")[0])
    new = [f"{name} ({path})" for path, name in found[0]]
    unsaid = lean_asked.not_named(scan.unsaid(sorted(changed), expected), lean_asked.request_words(ctx.run, request))
    facts = {"tree": tree, "base": ctx.base, "at": int(time.time()),
             "files": {"changed": sorted(changed), "unsaid": unsaid}, "modules": lean_modules.filled(ctx.repo),
             "secrets": secrets, "packages": packages, "new_packages": new, "guard": guard,
             "left_out": [clean_text(name)[:300] for name in trees.left_out(ctx.repo, ctx.run)],
             "signals": scan.signals(ctx.repo, ctx.base, commit, ctx.settings, [*new, *packages])}
    folder = tempfile.mkdtemp(prefix="lean-facts-")
    try:
        shims = lean_facts_shims.write_shims(os.path.join(folder, "shims"))
        copies = Copies(ctx, commit, folder, lean_tests.Budget(ctx.settings), settings_commands(ctx.settings, TESTS),
                        shims, said)
        copies.late = near.known(copies, ctx.base, getattr(ctx, "earlier", None))
        before = own.digest(ctx.spec, ctx.repo, shims)
        facts.update(tested(copies, ctx, changed, listed))
        facts["commands"] = copies.log
        if copies.late:
            facts["slow_suite"] = near.seen(copies, ctx.base)
        if own.digest(ctx.spec, ctx.repo, shims) != before:
            stop("could not check: a test changed the loop's own files")
        if facts["old_tests"]["changed"]:
            facts["signals"].append("old-test")
    finally:
        origin.unlink_dependencies(folder)
        loop_paths.rmtree(folder, ignore_errors=True)
    return facts


def named_runs(copies, tree, names, present):
    """Run the named tests' files one by one: (their suite, {file: commands}, {file: why}); no suite: run them all."""
    narrowed = copies.each_file(tree, present)
    if not narrowed:
        return None, {}, {}
    suites = {path: copies.suite(tree, f"the named tests of {path} on the change", commands)
              for path, commands in narrowed.items()}
    stopped = {path: suite.silent() for path, suite in suites.items()
               if any(run["end"] == "time" or run.get("outside") for run in suite.runs)}
    for path, suite in suites.items():
        seen = any(run["loads"] for run in suite.runs) or all(
            any(points.matches(name, one) for one in suite.tests.values())
            for name in names if points.parts(name)[0] == path)
        if path not in stopped and (suite.silent() or not seen):
            return None, {}, {}
    runs = {id(run): run for suite in suites.values() for run in suite.runs}
    return old.Suite(list(runs.values())), narrowed, stopped


def evidence_for(copies, ctx, changed, names, texts):
    """Return (the evidence of the named tests, why none could run): their files alone where the runner can."""
    present = [path for path in sorted({points.parts(name)[0] for name in names}) if texts[0](path)]
    now_tree = copies.tree("now", copies.commit)
    now, narrowed, stopped = named_runs(copies, now_tree, names, present)
    if now is None:  # side by side: a suite that cannot run within its limit is waited for once
        _, now = copies.side_by_side([(copies.tree("base", ctx.base), "every test without the change"),
                                      (now_tree, "every test on the change")])
    side = sorted(path for path, kind in changed.items() if kind != "D" and trees.is_side(path))
    green = bool(narrowed) or all(run["end"] == "pass" or run.get("empty") for run in copies.suite(
        copies.tree("base", ctx.base), "every test without the change").runs)  # no test yet: nothing was red
    found = points.Evidence(now, Before(copies, ctx.base, side, narrowed), *texts,
                            scan.added_lines(ctx.repo, ctx.base, copies.commit, changed),
                            [path for path, kind in changed.items() if kind == "A"], green)
    found.stopped = stopped
    found.changed, found.side = {path for path, kind in changed.items() if kind != "D"}, trees.is_side
    found.only = kinds.only_tests(set(changed), trees.is_side, texts[1], texts[0])
    return found, "" if narrowed else now.silent()


def tested(copies, ctx, changed, listed):
    """Return the facts that come from running: old_tests, points, lint. The named tests run first."""
    def now_tree():
        return copies.tree("now", copies.commit)

    shown, touched = points.read_shown(ctx.run), points.read_touched(ctx.run)
    names = [name for number, _ in listed if shown.get(number, ("",))[0] == "tests" for name in shown[number][1]]
    names += [name for _, how, name in touched if how == "altered"]
    silent, evidence, texts = "", None, None
    if copies.commands:
        texts = (reader(now_tree()), reader(copies.tree("base", ctx.base)))
    else:
        silent = "the project has no test command"
    if names and copies.commands:
        evidence, silent = evidence_for(copies, ctx, changed, names, texts)
    rows = points.judged(listed, shown, evidence, silent)
    if copies.commands:
        endless = evidence and any(run["end"] == "time" for run in evidence.now.runs)
        found, broken = old_tests(copies, ctx.base, changed, now_tree, endless)
    else:
        found, broken = {"state": "not-run", "why": silent, "broken": [], "red_before": [], "changed": [],
                         "settings": [], "files": [], "missing": 0}, []
    kept, found["changed"] = old.excused(broken, touched, texts, evidence)
    missing, unended = found.pop("package", None), found.pop("unended", False)
    brought = {"count": 0, "red": [], "errors": []}
    if copies.commands:
        brought = new.check(copies, changed, texts, (now_tree(), copies.tree("base", ctx.base)),
                            {"broken": kept, "red_before": found["red_before"]}, getattr(evidence, "stopped", {}))
        new.unsaid_points(rows, brought)
        if not missing and brought["red"]:  # a package only the new code needs shows in the new tests alone
            before, now = (old.Suite(new.runs_on(copies, tree)[0])
                           for tree in (copies.tree("base", ctx.base), now_tree()))
            missing = kinds.missing_package(before, now, reader(now_tree()), now_tree())
    for row in [*brought["red"], *brought["errors"]]:
        row.update({name: clean_text(value)[:300] for name, value in row.items()})
    found["broken"] = [clean_text(name)[:300] for name in kept]
    found["red_before"] = [clean_text(name)[:300] for name in found["red_before"]]
    for row in rows:
        row["why"] = clean_text(row["why"])[:600]
    found["files"] = [clean_text(line)[:300] for line in found["files"]]
    if found["state"] == "fail" and not found["broken"]:
        found["state"] = "not-run" if unended else "pass"  # every break was asked for; not every test ran
    found["reasons"], more = kinds.cleaned(found.pop("reasons", {}), missing, clean_text)
    if copies.commands:
        near.slow(copies, found, now_tree())
    return {"old_tests": found, "new_tests": brought, "points": rows, "lint": lint(copies, ctx), **more}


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
    brought = facts.get("new_tests") or {"red": [], "errors": []}
    found += [f"a new test is red: {row['test']}: {row['why']}" for row in brought["red"]]
    found += [f"`{row['command']}` ends with an error on the change: {row['why']}" for row in brought["errors"]]
    if not tries_left:
        return found
    found += [f"{point['id']} is not done: {point['why']}" for point in facts["points"] if point["state"] == "not-done"]
    found += [f"{kinds.SLOW}: `{row['line']}` (settings line `Command time limit`)"
              for row in facts["commands"] if row["end"] == "time"]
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
