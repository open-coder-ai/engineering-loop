"""The facts of a lean run: what the working tree really does, taken in clean copies of it. Nothing is believed."""
import argparse
import json
import os
import sys
import tempfile
import time
from types import SimpleNamespace

import lean_asked
import lean_facts_base as kept_base
import lean_facts_near as near
import lean_facts_new as new
import lean_facts_lacks as lacks
import lean_facts_old as old
import lean_facts_once as once
import lean_facts_origin as origin
import lean_facts_own as own
import lean_facts_points as points
import lean_facts_collected as collected
import lean_facts_printed as printed
import lean_facts_scan as scan
import lean_facts_shims
import lean_modules
import lean_facts_tree as trees
import lean_facts_weak as weak
import lean_facts_whole as whole
import lean_kinds as kinds
import lean_new_packages
import lean_tests
import loop_paths
import onboard_suites
from gate_base import git
from lean_facts_broken import old_tests, reader
from lean_facts_run import RED_BEFORE, Before, Copies, lint
from loop_md import clean_text, console_replace, stop
from onboard_rules import settings_commands

TESTS = ("Unit tests", "Integration tests", "End-to-end tests")


def take(ctx, said=None):
    """Return the facts of the working tree, writing no record; `said(text)` hears of each run that ended.

    `ctx.earlier`: the run's last facts, which may say the suite did not end. `ctx.base_runs`: the record's pointer to
    the base's kept runs. `ctx.early`: a red test near the change may delay the whole suite."""
    listed, expected, request = points.read_points(ctx.run)
    if not listed:
        stop(f"{ctx.run}: points.md holds no point (P1: ...), so nothing can be said of the request")
    base = trees.present_base(ctx.repo, ctx.base, getattr(ctx, "default", "main"))
    if git(ctx.repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False) is None:
        stop(f"the commit this run started from ({base[:12]}) is not in this clone: run "
             "`git fetch --unshallow origin`, then the same command again")
    ctx = SimpleNamespace(**{**vars(ctx), "base": base})
    trees.COLLECTED.clear()
    tree = trees.tree_id(ctx.repo, ctx.run)
    commit = trees.commit_of(ctx.repo, tree, ctx.base)
    changed = trees.changes(ctx.repo, ctx.base, commit)
    secrets, guard, locked = scan.scans(ctx.repo, ctx.base, commit)
    found = lean_new_packages.find(ctx.repo, ctx.base, commit)
    packages = scan.packages(found, request.split("\nFiles:")[0]) + locked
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
        pointer = getattr(ctx, "base_runs", None)
        copies.kept = kept_base.known(ctx.spec, ctx.base, copies.commands, pointer)
        copies.early = getattr(ctx, "early", False)
        before = own.digest(ctx.spec, ctx.repo, shims)
        facts.update(tested(copies, ctx, changed, listed))
        facts["files"].update(collected.said(facts["files"]))
        facts["commands"] = copies.log
        if copies.late:
            facts["slow_suite"] = near.seen(copies, ctx.base)
        rows = weak.unasked(ctx.repo, ctx.base, commit, changed, facts["old_tests"],
                            lean_asked.request_words(ctx.run, request))
        rows = [{**row, "test": clean_text(row["test"])[:300]} for row in rows]
        facts["unasked"] = [row for row in rows if row["how"] != "changed"]  # these wait for the person
        facts["otherwise"] = [row for row in rows if row["how"] == "changed"]  # these are a second reader's
        if own.digest(ctx.spec, ctx.repo, shims) != before:
            stop("could not check: a test changed the loop's own files")
        ran = copies.ran.get((copies.made.get("base"), ()))
        if held := pointer if copies.kept else kept_base.keep(ctx.spec, ctx.base, copies.commands, ran):
            facts["base_runs"] = held
        if facts["old_tests"]["changed"] or facts["otherwise"]:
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
            any(points.matches(name, one) or points.fits(name, one) for one in suite.tests.values())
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
    trees.COLLECTED |= collected.files(now.runs, now_tree, changed)
    side = sorted(path for path, kind in changed.items() if kind != "D" and trees.is_side(path))
    green = bool(narrowed) or all(run["end"] == "pass" or run.get("empty") for run in copies.suite(  # unread only
        copies.tree("base", ctx.base), "every test without the change").runs if not run["read"])
    found = points.Evidence(now, Before(copies, ctx.base, side, narrowed), *texts,
                            scan.added_lines(ctx.repo, ctx.base, copies.commit, changed),
                            [path for path, kind in changed.items() if kind == "A"], green)
    found.stopped = stopped
    found.changed, found.side = {path for path, kind in changed.items() if kind != "D"}, trees.is_side
    found.only = kinds.only_tests(set(changed), trees.is_side, texts[1], texts[0])
    if any(not run["read"] and run["ran"] for run in now.runs):
        found.unread = whole.Unread(found, copies, now_tree)
    return found, "" if narrowed or any(run["ran"] and run["end"] != "time" for run in now.runs) else now.silent()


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
    early = copies.early and copies.commands and once.red_near(copies, ctx.base, changed)
    copies.early = False  # asked once: what follows is the whole suite, or nothing more
    if early:
        found, broken = early
    elif copies.commands:
        endless = evidence and any(run["end"] == "time" for run in evidence.now.runs)
        found, broken = old_tests(copies, ctx.base, changed, now_tree, endless)
    else:
        found, broken = {"state": "not-run", "why": silent, "broken": [], "red_before": [], "changed": [],
                         "settings": [], "files": [], "missing": 0}, []
    if copies.commands and not early:
        base_tree = copies.tree("base", ctx.base)
        found["unsure"] = found["state"] == "not-run" and found["why"].endswith((printed.BLIND, old.CUT))
        seen = {one["file"] for run in new.runs_on(copies, base_tree)[0] for one in run["tests"]}
        found["unrun"] = [one["command"] for one in onboard_suites.left_out(base_tree, copies.commands, seen)]
    kept, found["changed"] = old.excused(broken, touched, texts, evidence)
    missing, unended, lacked = found.pop("package", None), found.pop("unended", False), {}
    brought = {"count": 0, "red": [], "errors": []}
    if early and not kinds.worth_sending({"old_tests": found}, [f"an old test is broken: {name}" for name in kept]):
        return tested(copies, ctx, changed, listed)  # nothing would go to the builder: the whole suite decides
    if copies.commands and not early:
        brought = new.check(copies, changed, texts, (now_tree(), copies.tree("base", ctx.base)),
                            {"broken": kept, "red_before": found["red_before"]}, getattr(evidence, "stopped", {}))
        new.unsaid_points(rows, brought)
        lacked = lacks.said(copies, rows, kept, now_tree(), copies.tree("base", ctx.base))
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
    if copies.commands and not early:
        near.slow(copies, found, now_tree())
        for name, lines in zip(("hangs", "unknown"), once.hangs(copies, ctx.base)):
            found[name] = [clean_text(line)[:300] for line in lines]
    return {"old_tests": found, "new_tests": brought, "points": rows, "lint": lint(copies, ctx), **lacked, **more}


def blocking(facts, tries_left=True):
    """Return what stops the run, as lines; with no tries left, only what no pull request may carry."""
    found = [f"an old test is broken: {name}" for name in facts["old_tests"]["broken"]]
    found += [f"an old test was {row['how']} and nobody asked for that: put it back as it was: {row['test']}"
              for row in facts.get("unasked") or []]
    found += [f"a secret: {line}" for line in facts["secrets"]]
    found += [f"the guard: {line.removeprefix('error: ')}" for line in facts["guard"] if line.startswith("error: ")]
    brought = facts.get("new_tests") or {"red": [], "errors": []}
    found += [f"a new test is red: {row['test']}: {row['why']}" for row in brought["red"]]
    found += [f"`{row['command']}` ends with an error on the change: {row['why']}" for row in brought["errors"]]
    found += [f"the change does not end: `{line}`" for line in facts["old_tests"].get("hangs") or []]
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
