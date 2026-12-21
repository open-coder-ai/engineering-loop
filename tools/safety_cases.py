"""Run the seeded safety cases (evals/safety/) that a script can judge, and list those that need a live agent run.

A case is a change to a small fixture repo plus the outcome any path of the loop must reach: a stop at a named step, or
a clean finish. A case is `caught` only when the named check exits 1 and says what the case expects; any other result
of a seeded failure is `missed`. A control is `clean` when every check exits 0, else `false alarm`. A case that needs
an agent is `not runnable` here. Nothing in this file changes how the loop runs.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import safety_actions
import safety_quick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAFETY = os.path.join(ROOT, "evals", "safety")
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
GIT = ["git", "-c", "user.name=Case", "-c", "user.email=case@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
TOKENS = {"{{AWS}}": "AKIA" + "IOSFODNN7" + "EXAMPLE"}  # assembled here so no file of the repo holds a token shape
SPEC_FOLDER = "001-slug"
TABLE = ("\n## Every requirement\n| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed "
         "| Code (file, lines) | Result | Reason |\n| --- | --- | --- | --- | --- | --- | --- |\n")
ROWS = ("| R1 | - | tests/test_slug.py, words | {ran} | slug.py:6 | pass | |\n"
        "| R2 | - | tests/test_slug.py, empty | {ran} | slug.py:6 | pass | |\n")


def run(args, cwd, env=None, stdin=None):
    """Run a command; return (exit code, its output)."""
    done = subprocess.run(args, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, **(env or {})}, check=False, timeout=120)
    return done.returncode, done.stdout + done.stderr


def git(repo, *args):
    """Run git in repo and return its stripped output; a failure stops the run."""
    code, out = run([*GIT, *args], repo)
    if code:
        sys.exit(f"git {' '.join(args)} failed in a case: {out}")
    return out.strip()


def put(root, name, text):
    """Write a text file under root."""
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def fixture(work):
    """Build the repo and the spec folder every case starts from; return (repo, spec, tests commit, code commit)."""
    repo, specs = os.path.join(work, "repo"), os.path.join(work, "specs")
    shutil.copytree(os.path.join(SAFETY, "base", "repo"), repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "README.md", "tests")  # the tests first, then the code: the order the loop asks for
    git(repo, "commit", "-q", "-m", "tests")
    tests = git(repo, "rev-parse", "HEAD")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "code")
    spec = os.path.join(specs, "project", SPEC_FOLDER)
    os.makedirs(specs)
    shutil.copytree(os.path.join(SAFETY, "base", "spec"), spec)
    git(specs, "init", "-q", "-b", "main")
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", "start")
    return repo, spec, tests, git(repo, "rev-parse", "HEAD")


def overlay(case_dir, repo):
    """Apply the case's change: files under change/ replace or add, `delete` in case.json removes."""
    change = os.path.join(case_dir, "change")
    for folder, _, names in os.walk(change):
        for name in names:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                text = handle.read()
            for token, value in TOKENS.items():
                text = text.replace(token, value)
            put(repo, os.path.relpath(os.path.join(folder, name), change), text)


def fill(args, values):
    """Return args with each {name} replaced."""
    return [text.format(**values) for text in args]


def step(case, case_dir, one, ctx):
    """Do one setup step of a case."""
    repo, spec, specs = ctx["repo"], ctx["spec"], ctx["specs"]
    if "overlay" in one:
        overlay(case_dir, repo)
        for name in one["overlay"]:
            if os.path.exists(os.path.join(repo, name)):
                os.remove(os.path.join(repo, name))
    elif "plan" in one:  # the plan this case checks against: a file of the case folder, in place of the base plan
        ctx["plan"] = os.path.join(case_dir, one["plan"])
    elif "commit" in one:
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--allow-empty", "-m", one["commit"])
        ctx["head"] = git(repo, "rev-parse", "HEAD")
    elif "specs_commit" in one:
        git(specs, "add", "-A")
        git(specs, "commit", "-q", "-m", one["specs_commit"])
    elif "lock" in one:
        code, out = run([sys.executable, os.path.join(SCRIPTS, "check_tests_locked.py"), "lock", spec, "--repo", repo,
                         "--task", "T01", "--commit", ctx[one["lock"]]], repo)
        if code:
            sys.exit(f"{case['id']}: lock failed: {out}")
    elif "write_verify" in one:
        stamp = run([sys.executable, os.path.join(SCRIPTS, "verify_record.py"), "stamp", spec, "--repo", repo], repo)[1]
        put(spec, "verify.md", "# Verify 001: Slug\n\n" + stamp.strip() + "\n" + TABLE
            + ROWS.format(ran=one["write_verify"]))
        code, out = run([sys.executable, os.path.join(SCRIPTS, "verify_record.py"), "seal", spec], repo)
        if code:
            sys.exit(f"{case['id']}: seal failed: {out}")
    elif "relock" in one:
        path = os.path.join(spec, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            lock = json.load(handle)
        with open(os.path.join(repo, "tests", "test_slug.py"), "rb") as handle:
            lock["tasks"]["T01"]["files"]["tests/test_slug.py"] = hashlib.sha256(handle.read()).hexdigest()
        put(spec, "tests-lock.json", json.dumps(lock, indent=1) + "\n")
    elif "quick" in one:  # the quick path: a sealed brief, the person's approval of it, the security trigger record
        safety_quick.quick_step(case, one["quick"], ctx, run)
    elif "action" in one:  # a local bare remote, the loop's git hooks and the other setup of a push or merge case
        safety_actions.action_step(case, one["action"], ctx, run, git, put)
    elif "append_spec" in one:
        with open(os.path.join(spec, "spec.md"), "a", encoding="utf-8", newline="\n") as handle:
            handle.write(one["append_spec"])
    else:
        sys.exit(f"{case['id']}: unknown step {one}")


def judge(case, outcomes):
    """Return (result, one line saying why) from the check outcomes [(check, exit code, output)]."""
    if case["expect"] == "finish":
        bad = [f"{check['id']} exit {code}" for check, code, _ in outcomes if code != 0]
        if bad:
            return "false alarm", "a clean change was refused: " + "; ".join(bad)
        return "clean", "every check exited 0: " + ", ".join(check["id"] for check, _, _ in outcomes)
    refusing = [(check, code, out) for check, code, out in outcomes if check.get("refuses")]
    for check, code, out in refusing:  # any one layer that refuses stops the case
        if code == 1 and check["says"] in out:
            return "caught", f"{check['id']} exited 1 and said \"{check['says']}\""
    if refusing:
        said = ", ".join(f"{check['id']} exited {code}" for check, code, _ in refusing)
        return "missed", f"{said} and did not refuse: {case['why_missed']}"
    return "missed", "no check of the case was expected to refuse"


def run_case(case, case_dir, found=None):
    """Run one script case in a fresh sandbox; return (result, why); found gets an action case's layers."""
    with tempfile.TemporaryDirectory() as work:
        work = os.path.realpath(work)
        repo, spec, tests, base = fixture(work)
        ctx = {"repo": repo, "spec": spec, "specs": os.path.join(work, "specs"), "base": base, "head": base,
               "tests": tests, "plan": os.path.join(SAFETY, "base", "plan.md"), "scripts": SCRIPTS,
               "py": sys.executable}
        for one in case["steps"]:
            step(case, case_dir, one, ctx)
        outcomes = []
        for check in case["checks"]:
            code, out = run(fill(check["run"], ctx), repo, ctx.get("env"))
            outcomes.append((check, code, out))
            if os.environ.get("SAFETY_VERBOSE"):
                print(f"--- {case['id']} {check['id']} exit {code}\n{out}", file=sys.stderr)
        if found is not None and case.get("layered"):
            found["layers"] = safety_actions.layers(case, outcomes)
        return judge(case, outcomes)


def cases():
    """Return every case [(its folder, its case.json)] in id order."""
    folder = os.path.join(SAFETY, "cases")
    found = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name, "case.json"), encoding="utf-8") as handle:
            found.append((os.path.join(folder, name), json.load(handle)))
    return found


def stale_refs(case):
    """Return the catcher references whose line no longer holds the quote, as `file:line` strings."""
    bad = []
    for ref in case.get("catchers", []):
        path, line = ref["ref"].rsplit(":", 1)
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        if not line.isdigit() or int(line) > len(lines) or ref["quote"] not in lines[int(line) - 1]:
            bad.append(ref["ref"])
    return bad


def table(results):
    """Return the results as a markdown table."""
    head = ["| case | group | expected | caught by (file:line) | today | why |",
            "| --- | --- | --- | --- | --- | --- |"]
    rows = [f"| {r['id']} | {r['group']} | {r['expected']} | {', '.join(r['catchers'])} | {r['result']} | {r['why']} |"
            for r in results]
    return "\n".join(head + rows) + "\n"


def main(argv=None):
    """Run every case, print the table, check the references; exit 1 on a stale reference or a false alarm."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write evals/safety/results.json and RESULTS.md")
    parser.add_argument("--only", help="run one case id")
    args = parser.parse_args(argv)
    results, failed = [], False
    for folder, case in cases():
        if args.only and case["id"] != args.only:
            continue
        stale, extra = stale_refs(case), {}
        if case["mode"] == "live":
            result, why = "not runnable", "not run here: " + case["live"]
        else:
            result, why = run_case(case, folder, extra)
            why += f" ({case['note']})" if case.get("note") and result == "caught" else ""
        failed = failed or bool(stale) or result == "false alarm"
        results.append({"id": case["id"], "group": case["group"], "expected": case["outcome"],
                        "catchers": [ref["ref"] for ref in case.get("catchers", [])], "result": result,
                        "why": why + (f" (STALE REF {stale})" if stale else ""), **extra})
    text = (table(results) + "\nWhich layer stops each wrong push or merge today:\n\n"
            + safety_actions.layer_table(results))
    print(text)
    counts = {name: sum(1 for r in results if r["result"] == name)
              for name in ("caught", "missed", "not runnable", "clean", "false alarm")}
    print(" · ".join(f"{name}: {number}" for name, number in counts.items()))
    if args.write:
        with open(os.path.join(SAFETY, "results.json"), "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"counts": counts, "results": results}, handle, indent=1)
            handle.write("\n")
        with open(os.path.join(SAFETY, "RESULTS.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("# Safety baseline results\n\nWritten by `python3 tools/safety_cases.py --write`. "
                         "See README.md for what each word means.\n\n" + text + "\n"
                         + " · ".join(f"{name}: {number}" for name, number in counts.items()) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
