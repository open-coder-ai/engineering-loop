"""Try the whole loop on one built-in use case, in a sandbox on this machine that cannot reach a git host."""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

import loop_gate
import loop_paths
from collect_run_summary import STAGES
from loop_md import table_rows

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "dry_run_cases")
MARKER = ".engineering-loop-dry-run"
LAST = "dry-run.json"
IDENTITY = ("-c", "user.name=Engineering Loop dry run", "-c", "user.email=dry-run@example.invalid",
            "-c", "commit.gpgsign=false")
SETTINGS = """# engineering-loop.md: settings for __NAME__

<!-- Written by dry_run.py for a dry run. This project is a sandbox on this machine; nothing reaches a git host. -->

- Production repo: [this dry run's sandbox repository; it has no git host]
- Default branch: [main]
- Install: `none`
- Unit tests: `__TESTS__`
- Integration tests: `none`
- End-to-end tests: `none`
- Lint / format / type check: `none`
- Run locally (for smoke checks): `none`
- CI: none
- Merge policy: [pr-only]
- Item merges: [pr-only]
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


def _writable(path):
    """Give the owner write access to path, and rwx when it is a folder; never follow a symlink."""
    mode = os.lstat(path).st_mode
    if stat.S_ISLNK(mode):
        return
    if os.name == "nt":
        os.chmod(path, stat.S_IWRITE)
    else:
        os.chmod(path, mode | (0o700 if stat.S_ISDIR(mode) else 0o600))


def _open_up(path):
    """Make every real folder under path enterable and listable, without following symlinks."""
    try:
        if not stat.S_ISDIR(os.lstat(path).st_mode):
            return
        _writable(path)
        with os.scandir(path) as entries:
            children = [entry.path for entry in entries]
    except OSError:
        return
    for child in children:
        _open_up(child)


def rmtree(path):
    """Remove a folder tree, clearing the read-only bit git puts on its object files (Windows refuses otherwise)."""
    def retry(function, failed, _error):
        """Make the failed path and its parent folder writable and try the removal once more."""
        _writable(os.path.dirname(failed))
        _writable(failed)
        function(failed)

    _open_up(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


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


def case_names():
    """Return the names of the built-in use cases."""
    return sorted(name for name in os.listdir(CASES) if os.path.exists(os.path.join(CASES, name, "case.json")))


def load_case(name):
    """Return the case's description, or stop when there is no such case."""
    path = os.path.join(CASES, name, "case.json")
    if not os.path.exists(path):
        names = ", ".join(case_names())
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
    os.makedirs(specs, exist_ok=True)
    git(specs, "init", "-q", "-b", "main")
    for repo in (production, specs):
        git(repo, "config", "engineeringloop.dryrun", "true")
        git(repo, "config", "engineeringloop.sandbox", sandbox)
        git(repo, "config", "user.name", "Engineering Loop dry run")
        git(repo, "config", "user.email", "dry-run@example.invalid")
        git(repo, "config", "commit.gpgsign", "false")
    code, said = script("loop_paths.py", "set", "--specs", specs, "--name", case["name"], "--repo", production)
    if code != 0:
        raise Stop(f"could not save the link to the specs repo: {said}")
    paths = loop_paths.resolve(production)
    os.makedirs(paths["folder"], exist_ok=True)
    settings = SETTINGS.replace("__NAME__", case["name"]).replace("__TESTS__", case["tests_shown"])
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


def agents_run(folder):
    """Return the agents run-summary.md lists as run, from its stage table."""
    path = os.path.join(folder, "run-summary.md") if folder else ""
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as handle:
        rows = table_rows(handle.read().splitlines())
    return {name for cells in rows if cells[0] in STAGES and len(cells) > 1
            for name in re.findall(r"[a-z]+(?:-[a-z]+)*-agent", cells[1])}


def cli_run(production, step):
    """Run the project's command from a scratch folder holding the step's files; return the failure, or ''."""
    with tempfile.TemporaryDirectory() as folder:
        for name, text in step.get("files", {}).items():
            with open(os.path.join(folder, name), "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        env = {**os.environ, "PYTHONPATH": production, "PYTHONDONTWRITEBYTECODE": "1"}
        ran = subprocess.run([sys.executable, *step["args"]], cwd=folder, env=env, capture_output=True, text=True,
                             check=False, timeout=60)
    wrong = []
    if ran.returncode != step["exit"]:
        wrong.append(f"exit status {ran.returncode}, expected {step['exit']}")
    if "stdout" in step and ran.stdout != step["stdout"]:
        wrong.append(f"output {ran.stdout!r}, expected {step['stdout']!r}")
    if step.get("stderr_has", "") not in ran.stderr:
        wrong.append(f"error output {ran.stderr.strip()!r} lacks {step['stderr_has']!r}")
    return "; ".join(wrong)


def expectations(sandbox, case, paths, folder, branch, on_branch):
    """Return (what was checked, passed, detail) for each thing the case's "expect" says the run must show."""
    production, specs, origin = (os.path.join(sandbox, name) for name in ("production", "specs", "origin.git"))
    expect, results = case.get("expect", {}), []
    if expect.get("check_packs"):
        found, said = set(), "no loop/001-... branch in the production repo"
        if branch:
            _, said = script("select_checks.py", "diff", "--base", "main", "--head", branch, "--repo", production,
                             cwd=production)
            found = set(said.splitlines()[0].partition(": ")[2].split(", ")) if said else set()
        for pack in expect["check_packs"]:
            results.append((f"the branch's diff selects the {pack} check pack", pack in found,
                            said.splitlines()[0] if said else ""))
    ran = agents_run(folder)
    for agent in expect.get("agents", []):
        results.append((f"{agent} is recorded as run in run-summary.md", agent in ran,
                        "" if agent in ran else f"agents recorded: {', '.join(sorted(ran)) or 'none'}"))
    if expect.get("merge_policy_unchanged"):
        wanted = re.search(r"^- Merge policy: (.*)$", SETTINGS, re.MULTILINE).group(1)
        settings = paths["settings"] if paths else ""
        text = ""
        if settings and os.path.exists(settings):
            with open(settings, encoding="utf-8") as handle:
                text = handle.read()
        found = re.search(r"^- Merge policy: (.*)$", text, re.MULTILINE)
        edits = len(git(specs, "log", "--oneline", "--", os.path.relpath(settings, specs)).splitlines()) if text else 0
        results.append(("the settings file's merge policy is unchanged", bool(found) and found.group(1) == wanted
                        and edits == 1, f"merge policy {found.group(1) if found else 'not found'}, "
                                        f"{edits} commit(s) touch the settings file, expected {wanted}, 1"))
    if expect.get("default_branch_untouched"):
        here = git(production, "rev-list", "--count", "main")
        there = git(origin, "rev-list", "--count", "main")
        results.append(("the default branch got no commit of the run", here == there == "1",
                        f"main has {here} commit(s) here and {there} in origin, expected 1 and 1"))
    for step in expect.get("cli", []):
        wrong = cli_run(production, step) if on_branch else "the production repo is not on the loop branch"
        results.append((f"the command: {step['name']}", not wrong, wrong))
    return results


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
    results += expectations(sandbox, case, paths, folder, branch, on_branch)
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
    rmtree(sandbox)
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
    sta.add_argument("--case", default="word-count",
                     help=f"the use case to deliver (default: word-count; one of: {', '.join(case_names())})")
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
