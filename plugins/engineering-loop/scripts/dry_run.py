"""Try the whole loop on one built-in use case, in a sandbox on this machine that cannot reach a git host."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import loop_gate
import loop_paths

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "dry_run_cases")
MARKER = ".engineering-loop-dry-run"
LAST = "dry-run.json"
IDENTITY = ("-c", "user.name=Engineering Loop dry run", "-c", "user.email=dry-run@example.invalid",
            "-c", "commit.gpgsign=false")
SETTINGS = """# engineering-loop.md: settings for __NAME__

<!-- Written by dry_run.py for a dry run. This project is a sandbox on this machine; nothing reaches a git host. -->

- Production repo: __KEY__
- Default branch: [main]
- Install: `none`
- Unit tests: `__TESTS__`
- Integration tests: `none`
- End-to-end tests: `none`
- Lint / format / type check: `none`
- Run locally (for smoke checks): `none`
- CI: none
- Merge policy: [pr-only]
- Allowed without asking: [nothing]
- Guardrails: [none (instructions only)]
- Guardrail offer: [not asked] (dry run)
- Template for new projects: none
- Paths the loop must not change: none
- Sensitive paths: [none]
- Models: explore [inherit] · write [inherit] · review [inherit]
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens
"""


class Stop(Exception):
    """The dry run could not be set up, reported or cleaned."""


def git(repo, *args):
    """Run git in a sandbox repository with the dry run's own identity, or stop with what git said."""
    result = subprocess.run(["git", "-C", repo, *IDENTITY, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise Stop(f"git {' '.join(args)} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def script(name, *args, cwd=None):
    """Run one of the loop's scripts and return (exit status, its output)."""
    result = subprocess.run([sys.executable, os.path.join(HERE, name), *args], capture_output=True, text=True,
                            cwd=cwd, check=False)
    return result.returncode, (result.stdout + result.stderr).strip()


def load_case(name):
    """Return the case's description, or stop when there is no such case."""
    path = os.path.join(CASES, name, "case.json")
    if not os.path.exists(path):
        names = ", ".join(sorted(os.listdir(CASES)))
        raise Stop(f"there is no case named {name}; choose one of: {names}")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def remember(sandbox):
    """Record the last sandbox started (or forget it) in the person's own folder."""
    path = os.path.join(loop_paths.home(), LAST)
    if sandbox is None:
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(loop_paths.home(), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"last": sandbox}, handle)
        handle.write("\n")


def sandbox_of(folder):
    """Return the sandbox to act on: the folder given, else the last one started; stop when it is not a sandbox."""
    if folder is None:
        path = os.path.join(loop_paths.home(), LAST)
        if not os.path.exists(path):
            raise Stop("no dry run has been started; run: dry_run.py start")
        with open(path, encoding="utf-8") as handle:
            folder = json.load(handle).get("last")
    folder = os.path.realpath(folder)
    if not os.path.exists(os.path.join(folder, MARKER)):
        raise Stop(f"{folder} is not a dry-run sandbox (it has no {MARKER} file)")
    return folder


def marked_case(sandbox):
    """Return the description of the case the sandbox was started for."""
    with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
        return load_case(json.load(handle)["case"])


def start(args):
    """Build the sandbox: a local bare origin, the production clone with the fixture, and a local specs repo."""
    case = load_case(args.case)
    if args.dir:
        sandbox = os.path.realpath(args.dir)
        if os.path.exists(sandbox) and os.listdir(sandbox):
            raise Stop(f"{sandbox} is not empty; name a new folder")
        os.makedirs(sandbox, exist_ok=True)
    else:
        sandbox = os.path.realpath(tempfile.mkdtemp(prefix="engineering-loop-dry-run-"))
    with open(os.path.join(sandbox, MARKER), "w", encoding="utf-8") as handle:
        json.dump({"case": case["name"]}, handle)
        handle.write("\n")
    origin, production, specs = (os.path.join(sandbox, name) for name in ("origin.git", "production", "specs"))
    os.makedirs(origin)
    git(origin, "init", "-q", "--bare", "-b", "main")
    shutil.copytree(os.path.join(CASES, case["name"], case["project"]), production,
                    ignore=shutil.ignore_patterns("__pycache__"))
    git(production, "init", "-q", "-b", "main")
    git(production, "add", "-A")
    git(production, "commit", "-q", "-m", f"{case['name']}: the project before the dry run")
    git(production, "remote", "add", "origin", origin)
    git(production, "push", "-q", "-u", "origin", "main")
    git(production, "config", "engineeringloop.dryrun", "true")
    git(production, "config", "engineeringloop.sandbox", sandbox)
    for repo in (production, specs):
        os.makedirs(repo, exist_ok=True)
    git(specs, "init", "-q", "-b", "main")
    for repo in (production, specs):
        git(repo, "config", "user.name", "Engineering Loop dry run")
        git(repo, "config", "user.email", "dry-run@example.invalid")
        git(repo, "config", "commit.gpgsign", "false")
    code, said = script("loop_paths.py", "set", "--specs", specs, "--name", case["name"], "--repo", production)
    if code != 0:
        raise Stop(f"could not save the link to the specs repo: {said}")
    paths = loop_paths.resolve(production)
    os.makedirs(paths["folder"], exist_ok=True)
    settings = (SETTINGS.replace("__NAME__", case["name"]).replace("__KEY__", paths["key"])
                .replace("__TESTS__", case["tests_shown"]))
    with open(paths["settings"], "w", encoding="utf-8", newline="\n") as handle:
        handle.write(settings)
    shutil.copyfile(os.path.join(CASES, case["name"], "USE-CASE.md"), os.path.join(sandbox, "USE-CASE.md"))
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", f"{case['name']}: settings for the dry run")
    remember(sandbox)
    print(f"sandbox: {sandbox}")
    print(f"production repo: {production}")
    print(f"specs repo: {specs}")
    print(f"use case: {os.path.join(sandbox, 'USE-CASE.md')}")
    print()
    with open(os.path.join(sandbox, "USE-CASE.md"), encoding="utf-8") as handle:
        print(handle.read().rstrip())
    return 0


def loop_branch(production):
    """Return the name of the first spec's loop branch in the production repo, or None."""
    found = git(production, "for-each-ref", "--format=%(refname:short)", "refs/heads/loop/001-*").splitlines()
    return found[0] if found else None


def checks(sandbox):
    """Return (what was checked, passed, detail) for every check of the sandbox's end state."""
    production, specs, origin = (os.path.join(sandbox, name) for name in ("production", "specs", "origin.git"))
    case, results = marked_case(sandbox), []

    def add(what, passed, detail=""):
        results.append((what, bool(passed), detail))

    branch = loop_branch(production)
    ahead = int(git(production, "rev-list", "--count", f"main..{branch}")) if branch else 0
    add("a loop/001-... branch with work on it", ahead > 0,
        f"{branch}: {ahead} commit(s) beyond main" if branch else "no loop/001-... branch in the production repo")
    current = git(production, "rev-parse", "--abbrev-ref", "HEAD")
    on_branch = branch is not None and current == branch
    command = [sys.executable if part == "__PYTHON__" else part for part in case["tests"]]
    ran = subprocess.run(command, cwd=production, capture_output=True, text=True, check=False)
    add("the project's tests pass", on_branch and ran.returncode == 0,
        (ran.stdout + ran.stderr).strip().splitlines()[-1] if on_branch and (ran.stdout + ran.stderr).strip()
        else f"the production repo is on {current}, not on the loop branch")
    try:
        paths = loop_paths.resolve(production)
        folder = loop_paths.spec_dir(paths, "001")
    except loop_paths.NotSet as error:
        paths, folder = None, None
        add("the link to the specs repo", False, str(error))
    for name in ("spec.md", "plan.md", "verify.md", "run-summary.md"):
        there = folder is not None and os.path.exists(os.path.join(folder, name))
        add(f"{name} in the spec folder", there, "" if there else f"missing from {folder or 'the specs repo'}")
    for what, name, extra in (
        ("requirement coverage (check_coverage.py)", "check_coverage.py", [folder or "", "--repo", production]),
        ("the verification record (verify_record.py check --pr)", "verify_record.py",
         ["check", folder or "", "--repo", production, "--pr"]),
        ("the loop's own rules before a pull request (loop_gate.py check pr)", "loop_gate.py",
         ["check", "pr", "--repo", production]),
    ):
        if folder is None or not on_branch:
            add(what, False, "no spec folder" if folder is None else "the production repo is not on the loop branch")
            continue
        code, said = script(name, *extra, cwd=production)
        add(what, code == 0, said.splitlines()[0] if code == 0 or not said else said.replace("\n", "; "))
    tracked = [name for name in git(production, "ls-files").splitlines() if loop_gate.LOOP_FILE.match(name)]
    add("no loop file in the production repo", not tracked, ", ".join(tracked))
    remotes = sorted(set(line.split()[1] for line in git(production, "remote", "-v").splitlines() if line.split()))
    local = all(os.path.realpath(url) == os.path.realpath(origin) for url in remotes)
    add("the only remote is the sandbox's own origin", bool(remotes) and local, ", ".join(remotes))
    left = folder is not None and os.path.exists(os.path.join(folder, ".run"))
    add("no working files left (.run/)", folder is not None and not left, os.path.join(folder, ".run") if left else "")
    pending = git(specs, "status", "--porcelain")
    add("the specs repo is committed", not pending, pending.replace("\n", "; "))
    return results


def report(args):
    """Print the end state of the dry run, one line per check, and its verdict."""
    sandbox = sandbox_of(args.dir)
    results = checks(sandbox)
    for what, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {what}{': ' + detail if detail else ''}")
    failed = [what for what, passed, _ in results if not passed]
    print(f"sandbox: {sandbox}")
    print(f"dry run: {'FAIL' if failed else 'PASS'} ({len(results) - len(failed)} of {len(results)} checks passed)")
    return 1 if failed else 0


def clean(args):
    """Remove the sandbox and the saved link to its specs repo."""
    sandbox = sandbox_of(args.dir)
    path = os.path.join(loop_paths.home(), "repos.json")
    if os.path.exists(path):
        saved = loop_paths.load()
        inside = sandbox + os.sep
        saved["projects"] = {key: entry for key, entry in saved["projects"].items()
                             if not (str(entry.get("root", "")) + os.sep).startswith(inside)}
        if str(saved.get("default", "")).startswith(inside):
            del saved["default"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(saved, handle, indent=2, sort_keys=True)
            handle.write("\n")
    shutil.rmtree(sandbox)
    last = os.path.join(loop_paths.home(), LAST)
    if os.path.exists(last):
        with open(last, encoding="utf-8") as handle:
            if os.path.realpath(json.load(handle).get("last", "")) == sandbox:
                remember(None)
    print(f"dry run: removed {sandbox}")
    return 0


def main(argv=None):
    """Run start, report or clean; exit 0 when done or passed, 1 when the report fails, 2 when it could not run."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sta = commands.add_parser("start", help="build the sandbox and print the use case")
    sta.add_argument("--dir", help="where to build the sandbox: a new or empty folder (default: the temp folder)")
    sta.add_argument("--case", default="word-count", help="the use case to deliver (default: word-count)")
    sta.set_defaults(run=start)
    rep = commands.add_parser("report", help="check the end state of the dry run")
    rep.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    rep.set_defaults(run=report)
    cln = commands.add_parser("clean", help="remove the sandbox and the saved link")
    cln.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    cln.set_defaults(run=clean)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Stop as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
