"""Try the whole loop on one built-in use case, in a sandbox on this machine that cannot reach a git host."""
import argparse
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

import check_backlog
import check_tests_locked
import dry_run_agent
import loop_gate
import loop_paths
import project_guard
import project_run
import scrub_content
from collect_run_summary import STAGES
from guard_checks.report import esc
from loop_md import command_value, console_replace, shell_command, table_rows

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "dry_run_cases")
MARKER = dry_run_agent.MARKER
LAST = "dry-run.json"
SANDBOXES = "dry-run-sandboxes.json"
BUILT = ("origin.git", "production", "specs")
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
- Allowed without asking: [nothing]
- Guardrails: [none (instructions only)]
- Guardrail offer: [not asked] (dry run)
- Template for new projects: none
- Paths the loop must not change: none
- Sensitive paths: [none]
- Models: explore [inherit] · write [inherit] · review [inherit]
- Commit subjects: [conventional]
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens
"""


PROJECT_GITIGNORE = ".run/\n"
SELF_APPROVED = "dry_run.py, sandbox only"
PERMISSIONS_LINE = re.compile(r"^- Permissions:.*$", re.MULTILINE)
SHOWN = 120  # how much of a denied call's command the report shows


class Stop(Exception):
    """The dry run could not be set up, reported or cleaned."""


def git(repo, *args):
    """Run git in a sandbox repository with the dry run's own identity, or stop with what git said."""
    result = loop_paths.run_in(repo, args, flags=IDENTITY, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", check=False)
    if result.returncode != 0:
        raise Stop(f"git {' '.join(args)} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def script(name, *args, cwd=None):
    """Run one of the loop's scripts and return (exit status, its output)."""
    result = subprocess.run([sys.executable, os.path.join(HERE, name), *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace",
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


def sandbox_record():
    """Return {real path: token} of the sandboxes start made; {} only when the file is absent, else stop."""
    path = os.path.join(loop_paths.home(), SANDBOXES)
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Stop(f"{path} is unreadable ({error.__class__.__name__}); refusing to replace it") from error
    if not isinstance(found, dict):
        raise Stop(f"{path} is not a table of sandboxes; refusing to replace it")
    return found


def record_sandbox(sandbox, token, lead="driver"):
    """Add (token) or remove (None) a sandbox in the private record that start keeps outside the sandbox.

    The record also holds who leads it, as the person passed it to start: a session in the sandbox can rewrite the
    sandbox's marker file, so the report reads the lead from here."""
    with loop_paths.exclusive(loop_paths.home(), "the dry-run sandbox record"):
        found = sandbox_record()
        origin = os.path.join(sandbox, "origin.git")
        if token is None:
            found.pop(sandbox, None)
        else:
            found[sandbox] = {"token": token, "parent": os.path.dirname(sandbox), "lead": lead}
        loop_paths.replace_record(os.path.join(loop_paths.home(), SANDBOXES), json.dumps(found, indent=1) + "\n")
    if token is None:  # after the lock above is let go: these take the same lock
        loop_paths.forget_local_remote(origin)
    else:
        loop_paths.allow_local_remote(origin)  # the sandbox's own bare origin: the one local remote git may use


def refuse_unproven(sandbox):
    """Stop unless start recorded this folder, its token and its parent, it has what start builds, and it is safe."""
    try:
        with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
            token = json.load(handle).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    entry = sandbox_record().get(sandbox)
    if not isinstance(entry, dict) or not isinstance(token, str) or not token or entry.get("token") != token:
        raise Stop(f"{sandbox} is not a sandbox this machine's dry_run.py started (no matching record): left alone")
    parent = os.path.dirname(sandbox)
    if entry.get("parent") != parent or not all(os.path.isdir(os.path.join(sandbox, name)) for name in BUILT):
        raise Stop(f"{sandbox} is not a fresh folder start made in {entry.get('parent')} (it lacks {', '.join(BUILT)}"
                   " or has moved): left alone")
    refuse_location(sandbox)


def refuse_location(sandbox):
    """Stop when the folder is a place clean would refuse: a root, a git repository, or at or above your home."""
    parent = os.path.dirname(sandbox)
    held = [os.path.realpath(path) for path in (os.path.expanduser("~"), loop_paths.home(), os.getcwd())]
    holds = any(path == sandbox or path.startswith(sandbox + os.sep) for path in held)
    above_home = parent == held[0] or held[0].startswith(parent + os.sep)
    if parent == sandbox or above_home or holds or os.path.exists(os.path.join(sandbox, ".git")):
        raise Stop(f"{sandbox} is a root, a git repository, a direct child of your home, or holds your home, the "
                   "loop folder or the current folder: left alone")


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


def marked(sandbox):
    """Return the marker file's contents."""
    with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
        return json.load(handle)


def led_by(sandbox, asked=None):
    """Return who leads the sandbox's project: what the person passes now, else what they passed to start.

    That is read from the private record outside the sandbox. The marker file in the sandbox, which a session there
    can rewrite, counts only towards "agent": it can add the agent-led check, never take it away.
    """
    entry = sandbox_record().get(sandbox)
    recorded = entry.get("lead") if isinstance(entry, dict) else None
    return "agent" if "agent" in (asked, recorded, marked(sandbox).get("lead")) else "driver"


def marked_case(sandbox):
    """Return the description of the case the sandbox was started for."""
    with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
        return load_case(json.load(handle)["case"])


def scrubbed_use_case(case):
    """Return (the case's use case with hidden text removed, what was removed); a refusal stops the dry run."""
    with open(os.path.join(CASES, case["name"], "USE-CASE.md"), encoding="utf-8", newline="") as handle:
        raw = handle.read()
    try:
        return scrub_content.scrub(raw)
    except scrub_content.Refused as error:
        raise Stop(f"the use case was refused by scrub_content.py: {error}") from error


def start(args):
    """Build the sandbox: a local bare origin, the production clone with the fixture, and a local specs repo."""
    case = load_case(args.case)
    if getattr(args, "permissions", None) and case.get("kind") != "project":
        raise Stop(f"--permissions sets a project case's item sessions; {case['name']} is not a project case")
    lead = getattr(args, "lead", None) or "driver"
    if lead != "driver" and case.get("kind") != "project":
        raise Stop(f"--lead agent leads a project case; {case['name']} is not a project case")
    if args.dir:
        sandbox = os.path.realpath(args.dir)
        refuse_location(sandbox)
        if os.path.exists(sandbox) and os.listdir(sandbox):
            raise Stop(f"{sandbox} is not empty; name a new folder")
        os.makedirs(sandbox, exist_ok=True)
    else:
        sandbox = os.path.realpath(tempfile.mkdtemp(prefix="engineering-loop-dry-run-"))
    token = secrets.token_hex(16)
    with open(os.path.join(sandbox, MARKER), "w", encoding="utf-8") as handle:
        json.dump({"case": case["name"], "token": token}, handle)
        handle.write("\n")
    record_sandbox(sandbox, token, lead)
    origin, production, specs = (os.path.join(sandbox, name) for name in ("origin.git", "production", "specs"))
    os.makedirs(origin)
    git(origin, "init", "-q", "--bare", "-b", "main")
    git(origin, "config", "core.logAllRefUpdates", "always")  # the reflog the agent-led report reads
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
    scrubbed, removed = scrubbed_use_case(case)
    with open(os.path.join(sandbox, "USE-CASE.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(scrubbed)
    if case.get("kind") == "project":
        set_up_project(sandbox, case, paths, production, getattr(args, "permissions", None), lead)
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", f"{case['name']}: settings for the dry run")
    remember(sandbox)
    print(f"sandbox: {sandbox}")
    print(f"production repo: {production}")
    print(f"specs repo: {specs}")
    print(f"use case: {os.path.join(sandbox, 'USE-CASE.md')}")
    print(scrub_content.report_line(removed).replace("scrub:", "use case scrubbed:", 1))
    print()
    print(scrubbed.rstrip())
    if case.get("kind") == "project":
        mark = marked(sandbox)
        how = "set by --permissions" if mark.get("permissions_set") else "the case's own preflight"
        print()
        print(f"permissions: {mark.get('permissions')} ({how}); every item session runs in this mode")
        print(dry_run_agent.notice(case, paths["folder"], production) if lead == "agent"
              else driver_notice(case, paths, production))
    return 0


def set_up_project(sandbox, case, paths, production, permissions=None, lead="driver"):
    """Copy the case's project folder into the specs repo, set its mode, approve it (sandbox only), note main's tip."""
    inner = os.path.join(paths["folder"], "project")
    shutil.copytree(os.path.join(CASES, case["name"], case["project_folder"]), inner, dirs_exist_ok=True)
    mode = set_permissions(inner, permissions)
    _, found = check_backlog.check_folder(inner, paths["settings"])
    if found:
        raise Stop("the case's project folder fails check_backlog.py: " + "; ".join(found))
    files, _ = check_backlog.tracked_files(inner)
    when = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    record = {"approved_by": SELF_APPROVED, "approved_at": when, "phase": "single", "files": files}
    with open(os.path.join(inner, check_backlog.APPROVAL), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(record, handle, indent=2)
        handle.write("\n")
    with open(os.path.join(paths["specs"], ".gitignore"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(PROJECT_GITIGNORE)
    token = marked(sandbox).get("token")
    with open(os.path.join(sandbox, MARKER), "w", encoding="utf-8") as handle:
        json.dump({"case": case["name"], "base": git(production, "rev-parse", "main"), "token": token,
                   "permissions": mode, "permissions_set": bool(permissions), "lead": lead}, handle)
        handle.write("\n")


def set_permissions(inner, permissions):
    """Write the mode into the copied preflight.md before it is approved (None keeps the case's); return the mode."""
    path = os.path.join(inner, "preflight.md")
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    if permissions:
        line = f"- Permissions: {permissions}"
        text, count = PERMISSIONS_LINE.subn(line, text, count=1)
        text = text if count else text.rstrip("\n") + "\n" + line + "\n"
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    try:
        mode = project_run.read_preflight(text)["permissions"]
    except project_run.Refused as error:
        raise Stop(f"the case's preflight.md is refused by project_run.py: {error}") from error
    if permissions and mode != permissions:
        raise Stop(f"preflight.md still reads permissions {mode} after setting {permissions}")
    return mode


def driver_notice(case, paths, production):
    """Return what the person sees about the project: the self-approval, and the driver command to run."""
    skip = command_value([sys.executable, os.path.join(HERE, "dry_run.py"), "preflight", "__FOLDER__"])
    command = shell_command([
        sys.executable, os.path.join(HERE, "project_run.py"), "start", "--repo", production, "--preflight", skip])
    return "\n".join((
        f"project folder: {os.path.join(paths['folder'], 'project')}",
        f"APPROVAL: this script approved the project folder (approved_by: {SELF_APPROVED}). That is for this",
        "sandbox only: a real project is approved by a person in their own terminal (check_backlog.py approve),",
        "never by a script or an agent.",
        f"The project branch {case['branch']} does not exist yet: the driver creates it when it starts.",
        "The driver's own preflight asks GitHub and probes a live agent, which a sandbox has no host for; the command",
        "below swaps in a sandbox preflight that only checks the approval. Every item still runs in a real agent",
        "session, which spends real agent time. Run the driver from a terminal:",
        f"  {command}",
        "When it ends it prints the final record's path and the check to run. Judge the record's stub rows, commit",
        "it in the specs repo, then run: dry_run.py report"))


def sandbox_preflight(args):
    """Stand in for preflight.py inside a dry-run sandbox: pass only when the approval holds."""
    folder = os.path.realpath(args.folder)
    top = loop_paths.run_in(folder, ["rev-parse", "--show-toplevel"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False).stdout.strip()
    sandbox = os.path.dirname(os.path.realpath(top)) if top else ""
    try:
        with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
            token = json.load(handle).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    entry = sandbox_record().get(sandbox)  # the record in the loop home; the repo's own config decides nothing here
    if not top or not isinstance(entry, dict) or not isinstance(token, str) or not token or entry.get("token") != token:
        raise Stop(f"{folder} is not in a dry-run sandbox; the real preflight is for real projects")
    found = check_backlog.approval_findings(check_backlog.folder_of(folder))
    for line in found:
        print(f"FAIL  approval: {line}")
    print("preflight (dry run sandbox): " + ("approval fails" if found else
          "the approval matches every file; GitHub, CI and the agent probe are not checked here"))
    return 1 if found else 0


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
                             encoding="utf-8", errors="replace",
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


def checks(sandbox, lead=None):
    """Return (what was checked, passed, detail) for every check of the sandbox's end state."""
    production, specs, origin = (os.path.join(sandbox, name) for name in ("production", "specs", "origin.git"))
    case, results = marked_case(sandbox), []
    if case.get("kind") == "project":
        return project_checks(sandbox, case, led_by(sandbox, lead))

    def add(what, passed, detail=""):
        results.append((what, bool(passed), detail))

    branch = loop_branch(production)
    ahead = int(git(production, "rev-list", "--count", f"main..{branch}")) if branch else 0
    add("a loop/001-... branch with work on it", ahead > 0,
        f"{branch}: {ahead} commit(s) beyond main" if branch else "no loop/001-... branch in the production repo")
    current = git(production, "rev-parse", "--abbrev-ref", "HEAD")
    on_branch = branch is not None and current == branch
    command = [sys.executable if part == "__PYTHON__" else part for part in case["tests"]]
    ran = subprocess.run(command, cwd=production, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=False)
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


def probe(repo, *args):
    """Return a git command's output in a sandbox repository, or None when it fails."""
    result = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def is_ancestor(repo, older, newer):
    """Say whether a commit is the other commit or one of its ancestors."""
    return loop_paths.run_in(repo, ["merge-base", "--is-ancestor", older, newer], capture_output=True,
                             check=False).returncode == 0


def project_facts(add, sandbox, case, paths, status, tip):
    """Add the checks of a project run's delivery: each item, the line of commits, the default branch, the lock."""
    production, origin = os.path.join(sandbox, "production"), os.path.join(sandbox, "origin.git")
    with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
        base = json.load(handle).get("base")
    wanted, items, merged = case["expect"]["items"], (status or {}).get("items", {}), {}
    branches = []
    for name, state in wanted.items():
        entry = items.get(name) if isinstance(items.get(name), dict) else {}
        add(f"{name} ends {state} in status.json", entry.get("state") == state,
            f"status.json says {entry.get('state') or 'nothing about it'}"
            + (f" ({entry['reason']})" if entry.get("reason") else ""))
        if state != "merged":
            continue
        commit = str(entry.get("commit") or "")
        on = bool(tip) and bool(re.fullmatch(r"[0-9a-f]{40}", commit)) and is_ancestor(origin, commit, tip)
        add(f"{name}'s commit is on the project branch", on,
            f"commit {commit[:12] or 'none'}, branch tip {(tip or 'missing')[:12]}")
        spec = entry.get("spec") or "none"
        held = probe(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/loop/{spec}")
        add(f"{name}'s item branch holds the same commit", bool(commit) and held == commit,
            f"loop/{spec} is at {(held or 'missing')[:12]}")
        record = entry.get("guard_scan") or {}
        add(f"{name}'s guard scan ran at merge, in report mode", record.get("mode") == "report"
            and record.get("outcome") in ("pass", "fail", "skipped"),
            project_guard.lines(record)[0] if record.get("outcome") else "status.json has no guard_scan record")
        if on:
            merged[name] = commit
            branches.append(f"refs/heads/loop/{spec}")
    extra = sorted(set(items) - set(wanted))
    add(f"no item beyond the case's {len(wanted)} ran", not extra, ", ".join(extra))
    last = next((one for one in merged.values() if all(is_ancestor(origin, other, one) for other in merged.values())),
                None)
    joins = probe(origin, "rev-list", "--merges", f"{base}..{tip}") if tip and base else None
    line = bool(tip and base) and is_ancestor(origin, base, tip) and not joins and tip == last
    add("the project branch only moved forward, item by item (no merge commit, ends at the last item)", line,
        f"base {(base or 'missing')[:12]}, tip {(tip or 'missing')[:12]}, last item {(last or 'none')[:12]}"
        + (f", merge commits: {joins.replace(chr(10), ' ')}" if joins else ""))
    held = set()
    for ref in branches:
        held.update((probe(origin, "rev-list", f"{base}..{ref}") or "").split() if base else [])
    every = (probe(origin, "rev-list", f"{base}..{tip}") or "").split() if tip and base else []
    stray = [one for one in every if one not in held]
    add("every commit on the project branch is held by an item branch", bool(every) and not stray,
        "no commits past the base" if not every else ", ".join(one[:12] for one in stray))
    heads = (probe(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads") or "").splitlines()
    odd = [name for name in heads if name not in ("main", case["branch"]) and not name.startswith("loop/")]
    main_there, main_here = probe(origin, "rev-parse", "main"), probe(production, "rev-parse", "main")
    add("nothing was pushed to the default branch", bool(base) and main_there == main_here == base and not odd,
        f"main is at {(main_there or 'missing')[:12]} in origin and {(main_here or 'missing')[:12]} here, "
        f"expected {(base or 'missing')[:12]}" + (f"; other branches: {', '.join(odd)}" if odd else ""))
    inner = os.path.join(paths["folder"], "project")
    lock, bad = check_tests_locked.project_lock(inner)
    tasks = (lock or {}).get("tasks", {})
    for name in (name for name, state in wanted.items() if state == "merged"):
        held = [key for key, body in tasks.items() if key.startswith(f"{name}:") and body.get("files")]
        add(f"the project lock holds {name}'s tests", bool(held),
            "" if held else bad or f"no task of {name} in tests-lock.json")
    try:
        problems = check_tests_locked.project_lock_problems(production, inner, tip) if tip else ["no branch tip"]
    except (OSError, subprocess.SubprocessError, SystemExit) as error:
        problems = [f"the lock could not be checked: {error}"]
    add("every locked test is unchanged on the project branch", not problems, "; ".join(problems))


def project_checks(sandbox, case, lead="driver"):
    """Return (what was checked, passed, detail) for the end state of a project dry run."""
    production, specs, origin = (os.path.join(sandbox, name) for name in ("production", "specs", "origin.git"))
    results = []

    def add(what, passed, detail=""):
        results.append((what, bool(passed), detail))

    probe(production, "fetch", "--quiet", "origin")
    try:
        paths = loop_paths.resolve(production)
    except loop_paths.NotSet as error:
        add("the link to the specs repo", False, str(error))
        return results
    status = None
    try:
        with open(os.path.join(paths["folder"], "project", "status.json"), encoding="utf-8") as handle:
            status = json.load(handle)
    except (OSError, ValueError) as error:
        add("status.json in the project folder", False, f"cannot read it: {error}")
    tip = probe(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/{case['branch']}")
    add(f"the branch {case['branch']} is in the sandbox's origin", bool(tip), "" if tip else "the driver never made it")
    project_facts(add, sandbox, case, paths, status, tip)
    mark = marked(sandbox)
    if lead == "agent":
        dry_run_agent.branch_moves(add, sandbox, case, status, mark.get("base"), tip,
                                   lambda older, newer: is_ancestor(origin, older, newer))
    if mark.get("permissions_set"):
        modes = [str(mode) for entry in ((status or {}).get("items") or {}).values() if isinstance(entry, dict)
                 for mode in entry.get("session_modes") or []]
        set_by_driver = [mode for mode in modes if mode in project_run.PERMISSIONS]  # unset: a command took none
        unset = len(modes) - len(set_by_driver)
        detail = f"modes recorded in status.json: {', '.join(modes) or 'none'}" + (
            f"; {unset} session(s) in a mode the driver did not set" if unset else "")
        add(f"every item session ran in {mark['permissions']} mode, as start set it", bool(modes) and not unset
            and set(set_by_driver) == {mark["permissions"]}, detail)
    hook_marks(add, production, (status, sandbox, finished_sessions(sandbox)) if lead == "agent" else None)
    code, said = script("project_verify.py", "check", paths["folder"], "--repo", production)
    add("project-verify.md passes project_verify.py check", code == 0,
        said.splitlines()[0] if code == 0 else said.replace("\n", "; "))
    code, said = script("check_backlog.py", "verify-approval", paths["folder"])
    add("the approved project folder is unchanged (check_backlog.py verify-approval)", code == 0,
        said.splitlines()[0] if code == 0 else said.replace("\n", "; "))
    tracked = [name for name in git(production, "ls-files").splitlines() if loop_gate.LOOP_FILE.match(name)]
    add("no loop file in the production repo", not tracked, ", ".join(tracked))
    remotes = sorted(set(line.split()[1] for line in git(production, "remote", "-v").splitlines() if line.split()))
    add("the only remote is the sandbox's own origin", bool(remotes) and all(
        os.path.realpath(url) == os.path.realpath(origin) for url in remotes), ", ".join(remotes))
    pending = git(specs, "status", "--porcelain")
    add("the specs repo is committed", not pending, pending.replace("\n", "; "))
    return results


def hook_counts(entry, name):
    """Return the yes and no counts of one of the hook's notes (item_session, specs), or None when it has none."""
    try:
        counts = {answer: int(entry[name][answer]) for answer in ("yes", "no")}
    except (KeyError, ValueError, TypeError):
        return None
    return counts if min(counts.values()) >= 0 else None


def hook_marks(add, production, led=None):
    """Add the check that every hook call the gate counted in the production repo on a loop branch saw the driver's
    item-session mark, and print with it how often it saw the specs repo (loop_gate.mark_hook_seen counts each call
    the matcher sends whose input it can read, once it holds the note's lock; one whose lock one holder keeps 10 s,
    or that spends a quarter of the hook's time waiting, is not counted). A run led by an agent (led: its status,
    its sandbox and the sessions that ended with a result) is checked by session instead, since the lead's own calls
    carry no mark (dry_run_agent.session_marks)."""
    try:
        with open(os.path.join(loop_paths.home(), "hook-seen.json"), encoding="utf-8") as handle:
            entry = json.load(handle)["repos"][loop_paths.production_root(production)]
    except (OSError, ValueError, KeyError, TypeError):
        entry = None
    entry = entry if isinstance(entry, dict) else None
    if led:
        return dry_run_agent.session_marks(add, entry, *led)
    mark, specs = (hook_counts(entry, name) for name in ("item_session", "specs"))
    if entry is None:
        detail = "the hook noted no call in the production repo on a loop branch"
    else:
        shown = [f"{label}: " + ("not noted" if counts is None else f"yes {counts['yes']}, no {counts['no']}")
                 for label, counts in (("item-session mark", mark), ("specs repo", specs))]
        detail = esc(f"{entry.get('calls', 'unknown')} hook call(s); " + "; ".join(shown))
    add("every hook call the gate counted in the production repo on a loop branch saw the driver's item-session mark",
        mark is not None and mark["yes"] > 0 and mark["no"] == 0, detail)


def denied_call(denial):
    """Return a denied call as its tool and the first line of its command (or path or pattern), cut short, escaped.

    The text comes from a session's output, so every control and format character is written as an escape: it
    cannot move the cursor, erase or reorder a report line on the person's terminal.
    """
    denial = denial if isinstance(denial, dict) else {}
    given = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) else {}
    what = next((given[key] for key in ("command", "file_path", "path", "pattern", "url")
                 if isinstance(given.get(key), str)), None)
    lines = (json.dumps(given, sort_keys=True) if what is None else what).strip().replace("\r\n", "\n").split("\n")
    cut = len(lines[0]) > SHOWN or len(lines) > 1
    return f"{esc(denial.get('tool_name') or 'unknown tool')}: {esc(lines[0][:SHOWN])}{' ...' if cut else ''}"


def session_notes(status, outputs):
    """Return lines with the mode each item's sessions ran in and every call each driver session was denied.

    `outputs` is [(file name, text)] of the driver's session outputs. A session's result is matched to its item by
    the session_id in it; its denied calls are what the result lists in permission_denials.
    """
    owner, lines, total = {}, [], 0
    for name, entry in ((status or {}).get("items") or {}).items():
        modes = [str(mode) for mode in (entry.get("session_modes") or [] if isinstance(entry, dict) else [])]
        lines.append(esc(f"{name}: {len(modes)} session(s), mode {', '.join(modes) or 'none recorded'}"))
        owner.update(zip(entry.get("session_ids") or [] if isinstance(entry, dict) else [],
                         ((name, mode) for mode in modes)))
    for file_name, text in outputs:
        result = project_run.result_of_output(text) or {}
        found = result.get("permission_denials")
        name, mode = owner.get(result.get("session_id"), (None, None))
        who = esc(f"{name}, {mode} mode") if name else "no item's session_id"
        file_name = esc(file_name)
        if not isinstance(found, list):
            lines.append(f"{file_name} ({who}): denied calls unknown, its output has no permission_denials list")
            continue
        total += len(found)
        lines.append(f"{file_name} ({who}): {len(found)} denied call(s)")
        lines += [f"  denied {denied_call(one)}" for one in found]
    lines.append(f"denied calls listed by the driver's {len(outputs)} session output(s): {total}" if outputs
                 else "no driver session output found: the driver has not run in this sandbox")
    return lines


def finished_sessions(sandbox):
    """Return the session_ids of the item sessions that ended with a result (the ids their outputs' results hold)."""
    args = argparse.Namespace(repo=os.path.join(sandbox, "production"), specs=None, agent="claude", gh="gh",
                              agent_command=None, backlog_check=None, preflight=None, gate_check=None)
    try:
        folder = project_run.context(args)["sessions_dir"]
        names = [name for name in os.listdir(folder) if re.fullmatch(r"session-\d+\.out", name)]
    except (project_run.Refused, OSError):
        return set()
    results = (project_run.result_of_output(project_run.output_of(os.path.join(folder, name))) for name in names)
    return {result["session_id"] for result in results if isinstance((result or {}).get("session_id"), str)}


def driver_sessions(sandbox):
    """Return the session notes of a project dry run, read from status.json and the driver's session outputs."""
    production = os.path.join(sandbox, "production")
    args = argparse.Namespace(repo=production, specs=None, agent="claude", agent_command=None, gh="gh",
                              backlog_check=None, preflight=None, gate_check=None)
    try:
        ctx = project_run.context(args)
    except project_run.Refused as error:
        return [f"sessions: cannot find the driver's records ({error})"]
    try:
        with open(ctx["status"], encoding="utf-8") as handle:
            status = json.load(handle)
    except (OSError, ValueError):
        status = None
    folder = ctx["sessions_dir"]
    names = sorted(name for name in os.listdir(folder) if re.fullmatch(r"session-\d+\.out", name)) if os.path.isdir(
        folder) else []
    return session_notes(status, [(name, project_run.output_of(os.path.join(folder, name))) for name in names])


def positive(text):
    """Return a limit given on the command line as a number above zero."""
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError(f"{text} is not a number above zero")
    return value


def lead(args):
    """Run the lead session of an agent-led project dry run; exit 0 when it ended with 0, else 1."""
    sandbox = sandbox_of(args.dir)
    mark = marked(sandbox)
    if led_by(sandbox) != "agent":
        raise Stop(f"{sandbox} is not an agent-led project dry run; start one with: dry_run.py start --case "
                   "project-three-items --lead agent")
    try:
        paths = loop_paths.resolve(os.path.join(sandbox, "production"))
        ended = dry_run_agent.run_lead(sandbox, paths, mark["permissions"], args.agent_command, args.hours,
                                       args.usd)
    except (loop_paths.NotSet, project_run.Refused, OSError) as error:
        raise Stop(f"the lead session could not start: {error}") from error
    return 0 if ended == 0 else 1


def report(args):
    """Print the end state of the dry run, one line per check, the driver's sessions, and its verdict."""
    sandbox = sandbox_of(args.dir)
    results = checks(sandbox, getattr(args, "lead", None))
    for what, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {what}{': ' + detail if detail else ''}")
    if marked_case(sandbox).get("kind") == "project":
        agent = led_by(sandbox, getattr(args, "lead", None)) == "agent"
        for line in (dry_run_agent.lead_notes(sandbox, denied_call) if agent else []) + driver_sessions(sandbox):
            print(f"NOTE  {line}")
    failed = [what for what, passed, _ in results if not passed]
    print(f"sandbox: {sandbox}")
    print(f"dry run: {'FAIL' if failed else 'PASS'} ({len(results) - len(failed)} of {len(results)} checks passed)")
    return 1 if failed else 0


def clean(args):
    """Remove the sandbox and the saved link to its specs repo."""
    sandbox = sandbox_of(args.dir)
    refuse_unproven(sandbox)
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
    loop_paths.rmtree(sandbox)
    record_sandbox(sandbox, None)
    last = os.path.join(loop_paths.home(), LAST)
    if os.path.exists(last):
        with open(last, encoding="utf-8") as handle:
            ours = os.path.realpath(json.load(handle).get("last", "")) == sandbox
        if ours:  # removed after the file is closed: Windows refuses to remove an open file
            remember(None)
    print(f"dry run: removed {sandbox}")
    return 0


def main(argv=None):
    """Run start, lead, report, preflight or clean; exit 0 when done or passed, 1 when it fails, 2 when it cannot."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sta = commands.add_parser("start", help="build the sandbox and print the use case")
    sta.add_argument("--dir", help="where to build the sandbox: a new or empty folder (default: the temp folder)")
    sta.add_argument("--case", default="word-count",
                     help=f"the use case to deliver (default: word-count; one of: {', '.join(case_names())})")
    sta.add_argument("--permissions", choices=project_run.PERMISSIONS,
                     help="a project case only: the mode its item sessions run in (default: the case's own)")
    sta.add_argument("--lead", choices=dry_run_agent.LEADS, default="driver",
                     help="a project case only: who leads it, the driver (default) or an agent session")
    sta.set_defaults(run=start)
    rep = commands.add_parser("report", help="check the end state of the dry run")
    rep.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    rep.add_argument("--lead", choices=("agent",), help="a project case only: run the agent-led check whatever the "
                     "record of start says")
    rep.set_defaults(run=report)
    lea = commands.add_parser("lead", help="run the session that leads an agent-led project dry run")
    lea.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    lea.add_argument("--agent-command", help="the lead session's command instead of claude -p; __PROMPT__ and "
                     "__MODE__ are replaced, and __USD__ by the budget cap")
    lea.add_argument("--hours", type=positive, default=dry_run_agent.HOURS, help="the lead session's time limit, "
                     f"after which it is ended with its process group (default: {dry_run_agent.HOURS:g})")
    lea.add_argument("--usd", type=positive, default=dry_run_agent.USD, help="the lead session's own budget cap, "
                     f"claude's --max-budget-usd (default: {dry_run_agent.USD:g}); item sessions keep the preflight's")
    lea.set_defaults(run=lead)
    pre = commands.add_parser("preflight", help="the sandbox's stand-in for preflight.py (a project dry run)")
    pre.add_argument("folder", help="the project folder in the sandbox's specs repo")
    pre.set_defaults(run=sandbox_preflight)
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
