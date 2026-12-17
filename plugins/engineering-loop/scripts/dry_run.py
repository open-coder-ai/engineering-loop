"""Try the whole loop on one built-in use case, in a sandbox on this machine that cannot reach a git host."""
import argparse
import contextlib
import datetime
import io
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile

import approval_chain
import check_backlog
import check_tests_locked
import dry_run_agent
import dry_run_exec
import dry_run_repeat
import gate_unread
import loop_gate
import loop_paths
import model_choice
import project_guard
import project_run
import scrub_content
from collect_run_summary import STAGES
from dry_run_home import (LAST, SANDBOXES, Stop, in_home, inside_a_sandbox,  # noqa: F401
                          inside_home, last_path, person_home, person_record, read_last, record_sandbox,
                          refuse_failed, remember, remember_gone, sandbox_home, sandbox_record, step_refused,
                          write_record)
from guard_checks.report import esc
from loop_md import console_replace, table_rows

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "dry_run_cases")
MARKER = dry_run_agent.MARKER
OWN_SPEC_FINDING = "spec.md was added after approval"  # the one finding a feature's own spec stage makes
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
- Models: __MODELS__
- Commit subjects: [conventional]
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens
"""


PROJECT_GITIGNORE = ".run/\n"
SELF_APPROVED = "dry_run.py, sandbox only"
CLI_SECONDS = 60  # the longest one command of a case's "cli" expectations may run
SCRIPT_SECONDS = 900  # the longest one loop script or one case test command may run (project_run.COMMAND_SECONDS)
PERMISSIONS_LINE = re.compile(r"^- Permissions:.*$", re.MULTILINE)


def models_line(args):
    """Return the Models line value: all four groups, each the person's answer on the command line, else `unset`
    (the dry-run skill asks for the answers and passes them; a run never starts on an unset group)."""
    named = model_choice.clean(model_choice.from_args(args))
    return " · ".join(f"{group} [{named.get(group, 'unset')}]" for group in model_choice.ALL)


def git(repo, *args):
    """Run git in a sandbox repository with the dry run's own identity, or stop with what git said."""
    result = loop_paths.run_in(repo, args, flags=IDENTITY, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", check=False)
    if result.returncode != 0:
        raise Stop(f"git {' '.join(args)} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def script(name, *args, cwd=None):
    """Run one of the loop's scripts and return (exit status, its output)."""
    try:
        result = subprocess.run([sys.executable, os.path.join(HERE, name), *args], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", cwd=cwd, check=False, timeout=SCRIPT_SECONDS)
    except subprocess.TimeoutExpired:
        return 124, f"{name} did not finish in {SCRIPT_SECONDS} seconds and was stopped"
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


def layered(case, layout):
    """Return the case as it reads on a layout: layout 2 lays the case's "layout2" entry over it (expect keys merge)."""
    over = case.get("layout2") if layout == 2 else None
    if not over:
        return case
    return {**case, **over, "expect": {**case.get("expect", {}), **over.get("expect", {})}}


def case_layout(case, asked=None):
    """Return the layout a case starts on: the one asked for, else the case's own, else 1 (P9 changes the default)."""
    layout = asked or case.get("layout") or 1
    if layout == 1 and case.get("layout") == 2:
        raise Stop(f"{case['name']} has no layout-1 form")
    if layout == 2 and not (case.get("layout") == 2 or case.get("layout2") or case.get("kind") != "project"):
        raise Stop(f"{case['name']} has no layout-2 form")
    return layout


def refuse_unproven(sandbox):
    """Stop unless start recorded this folder, its token and its parent, it has what start builds, and it is safe."""
    try:
        with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
            token = json.load(handle).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    if gate_unread.item_session():  # a dry run is cleaned by the person, never by a session in it
        raise Stop("clean is refused in a loop item session: a person cleans a dry run; left alone")
    if inside_a_sandbox(os.getcwd()):
        raise Stop("clean is refused from a folder inside a dry-run sandbox: run it from outside; left alone")
    if inside_a_sandbox(person_home()):  # a session can write a loop home in a sandbox, and forge a record there
        raise Stop(f"the loop home {person_home()} is in a dry-run sandbox, so its record proves nothing: left alone")
    entry = person_record().get(sandbox)
    if not isinstance(entry, dict) or not isinstance(token, str) or not token or entry.get("token") != token:
        raise Stop(f"{sandbox} is not a sandbox this machine's dry_run.py started (no matching record in the loop "
                   "home): left alone; one started before DR-ISO-1 is cleaned by the version that started it")
    parent = os.path.dirname(sandbox)
    if entry.get("parent") != parent or not all(os.path.isdir(os.path.join(sandbox, name)) for name in BUILT):
        raise Stop(f"{sandbox} is not a fresh folder start made in {entry.get('parent')} (it lacks {', '.join(BUILT)}"
                   " or has moved): left alone")
    refuse_location(sandbox)


def refuse_location(sandbox):
    """Stop when the folder is a place clean would refuse: a root, a git repository, a child of home or holding it."""
    parent = os.path.dirname(sandbox)
    held = [os.path.realpath(path) for path in (os.path.expanduser("~"), person_home(), os.getcwd())]
    why = []
    if parent == sandbox:
        why.append("a root")
    if os.path.exists(os.path.join(sandbox, ".git")):
        why.append("a git repository")
    if parent == held[0]:
        why.append("a direct child of your home")
    if any(path == sandbox or path.startswith(sandbox + os.sep) for path in held):
        why.append("a folder that holds your home, the loop folder or the current folder")
    if why:
        raise Stop(f"{sandbox} is {' and '.join(why)}: left alone")


def sandbox_of(folder):
    """Return the sandbox to act on: the folder given, else the last one started; stop when it is not a sandbox."""
    if folder is None:
        folder = read_last()
        if folder is None:
            raise Stop("no dry run has been started; run: dry_run.py start")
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
    entry = person_record().get(sandbox)
    recorded = entry.get("lead") if isinstance(entry, dict) else None
    return "agent" if "agent" in (asked, recorded, marked(sandbox).get("lead")) else "driver"


def sandbox_layout(sandbox):
    """Return the layout of the sandbox's project folder, from its own marker: 2, else 1."""
    try:
        return loop_paths.resolve(os.path.join(sandbox, "production")).get("layout") or 1
    except loop_paths.NotSet:
        return 1


def marked_case(sandbox):
    """Return the description of the case the sandbox was started for, as it reads on the sandbox's layout."""
    with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
        return layered(load_case(json.load(handle)["case"]), sandbox_layout(sandbox))


def scrubbed_use_case(case, layout=1):
    """Return (the case's use case with hidden text removed, what was removed); a refusal stops the dry run."""
    named = layered(case, layout).get("use_case") or "USE-CASE.md"
    with open(os.path.join(CASES, case["name"], named), encoding="utf-8", newline="") as handle:
        raw = handle.read()
    try:
        return scrub_content.scrub(raw)
    except scrub_content.Refused as error:
        raise Stop(f"the use case was refused by scrub_content.py: {error}") from error


def start(args):
    """Build the sandbox: a local bare origin, the production clone with the fixture, and a local specs repo."""
    case = load_case(args.case)
    layout = case_layout(case, getattr(args, "layout", None))
    case = layered(case, layout)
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
    os.makedirs(sandbox_home(sandbox), exist_ok=True)
    with inside_home(sandbox):  # the record, the grants and every later file of the run go in the sandbox's own home
        return build(args, sandbox, token, case, layout, lead)


def build(args, sandbox, token, case, layout, lead):
    """Build the sandbox's repositories and records, with its own loop home as the loop's home; return 0."""
    record_sandbox(sandbox, token, lead)
    origin, production, specs = (os.path.join(sandbox, name) for name in ("origin.git", "production", "specs"))
    os.makedirs(origin)
    git(origin, "init", "-q", "--bare", "-b", "main")
    git(origin, "config", "core.logAllRefUpdates", "always")  # the reflog the agent-led report reads
    shutil.copytree(os.path.join(CASES, case["name"], case["project"]), production,
                    ignore=shutil.ignore_patterns("__pycache__"))
    git(production, "init", "-q", "-b", "main")
    git(production, "add", "-A")
    git(production, "commit", "-q", "-m", loop_paths.subject("dry_run_project", name=case["name"]))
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
    if layout == 2:
        write_layout(paths["folder"])
        paths = loop_paths.resolve(production)
    settings = SETTINGS.replace("__NAME__", case["name"]).replace("__TESTS__", case["tests_shown"])
    settings = settings.replace("__MODELS__", models_line(args))
    with open(paths["settings"], "w", encoding="utf-8", newline="\n") as handle:
        handle.write(settings)
    scrubbed, removed = scrubbed_use_case(case, layout)
    with open(os.path.join(sandbox, "USE-CASE.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(scrubbed)
    if case.get("kind") == "project":
        (set_up_layout2 if layout == 2 else set_up_project)(sandbox, case, paths, production,
                                                            getattr(args, "permissions", None), lead)
    elif layout == 2:
        with open(os.path.join(paths["folder"], "single", loop_paths.SPLIT_FILE), "w", encoding="utf-8",
                  newline="\n") as handle:
            handle.write("kind: single\n")
    git(specs, "add", "-A")
    git(specs, "commit", "-q", "-m", loop_paths.subject("dry_run_settings", name=case["name"]))
    keep_built(sandbox)
    remember(sandbox)
    print(f"sandbox: {sandbox}")
    print(f"production repo: {production}")
    print(f"specs repo: {specs}")
    print(f"use case: {os.path.join(sandbox, 'USE-CASE.md')}")
    print(f"loop home: {sandbox_home(sandbox)} (this sandbox's own; run a loop script in the sandbox with "
          "dry_run.py exec [script] [words], which gives it this home: never set ENGINEERING_LOOP_HOME yourself)")
    print(scrub_content.report_line(removed).replace("scrub:", "use case scrubbed:", 1))
    print()
    print(scrubbed.rstrip())
    if case.get("kind") == "project":
        mark = marked(sandbox)
        how = "set by --permissions" if mark.get("permissions_set") else "the case's own preflight"
        print()
        print(f"permissions: {mark.get('permissions')} ({how}); every item session runs in this mode")
        print("project folder: " + (paths["folder"] if layout == 2 else os.path.join(paths["folder"], "project")))
    return 0


def write_layout(folder):
    """Write the layout-2 marker into a project folder, and the single split's folder a single-spec run files under."""
    os.makedirs(os.path.join(folder, "single"), exist_ok=True)
    with open(os.path.join(folder, loop_paths.LAYOUT), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(loop_paths.LAYOUT_LINE + "\n")


def project_splits(paths):
    """Return {split name: folder} of the layout-2 project splits (kind: project) of the project folder."""
    return {name: folder for name, folder in loop_paths.split_dirs(paths).items()
            if loop_paths.split_kind(folder) == "project"}


def set_up_layout2(sandbox, case, paths, production, permissions=None, lead="driver"):
    """Layout 2: copy the case's splits and features into the project folder, set the mode, approve each split with
    all its features (sandbox only), note main's tip. The single split write_layout made is taken away again."""
    loop_paths.rmtree(os.path.join(paths["folder"], "single"))
    shutil.copytree(os.path.join(CASES, case["name"], case["project_folder"]), paths["folder"], dirs_exist_ok=True)
    modes = set()
    for split, folder in sorted(project_splits(paths).items()):
        modes.add(set_permissions(folder, permissions))
        _, found = check_backlog.check_split(folder)
        if found:
            raise Stop(f"the case's split {split} fails check_backlog.py: " + "; ".join(found))
        names = sorted(loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = check_backlog.approve_split(folder, SELF_APPROVED, names)
        if code != 0:
            raise Stop(f"could not approve the split {split} (sandbox only): {said.getvalue().strip()}")
    if len(modes) != 1:
        raise Stop(f"the case's splits run in different permission modes ({', '.join(sorted(modes))}): use one")
    with open(os.path.join(paths["specs"], ".gitignore"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(PROJECT_GITIGNORE)
    token = marked(sandbox).get("token")
    with open(os.path.join(sandbox, MARKER), "w", encoding="utf-8") as handle:
        json.dump({"case": case["name"], "base": git(production, "rev-parse", "main"), "token": token,
                   "permissions": modes.pop(), "permissions_set": bool(permissions), "lead": lead}, handle)
        handle.write("\n")


def set_up_project(sandbox, case, paths, production, permissions=None, lead="driver"):
    """Copy the case's project folder into the specs repo, set its mode, approve it (sandbox only), note main's tip."""
    inner = os.path.join(paths["folder"], "project")
    shutil.copytree(os.path.join(CASES, case["name"], case["project_folder"]), inner, dirs_exist_ok=True)
    mode = set_permissions(inner, permissions)
    _, found = check_backlog.check_folder(inner, paths["settings"])
    if found:
        raise Stop("the case's project folder fails check_backlog.py: " + "; ".join(found))
    files, _ = check_backlog.tracked_files(inner)
    when = loop_paths.utc_now()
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


def approval_findings(folder):
    """Return what differs from the approval: a layout-1 project folder, or each split of a layout-2 one with its
    features (a split folder, or the project folder holding splits, is named)."""
    if not os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE)) and not os.path.isfile(
            os.path.join(folder, loop_paths.LAYOUT)):
        return check_backlog.approval_findings(check_backlog.folder_of(folder))
    splits = [folder] if os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE)) else [
        one for one in loop_paths.child_dirs(folder, loop_paths.SPLIT_FILE).values()
        if loop_paths.split_kind(one) == "project"]
    found = []
    for split in splits:
        found += [f"{os.path.basename(split)}: {line}" for line in check_backlog.approval_findings(split)]
        for name, path in loop_paths.child_dirs(split, loop_paths.FEATURE_FILE).items():
            found += [f"{name}: {line}" for line in check_backlog.feature_approval_findings(path)
                      if not (line == OWN_SPEC_FINDING and approval_chain.own_spec(path))]
    return found


def sandbox_preflight(args):
    """Stand in for preflight.py inside a dry-run sandbox: pass only when the approval holds."""
    folder = os.path.realpath(args.folder)
    top = loop_paths.run_in(folder, ["rev-parse", "--show-toplevel"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False).stdout.strip()
    sandbox = os.path.dirname(os.path.realpath(top)) if top else ""
    if not sandbox or not os.path.exists(os.path.join(sandbox, MARKER)):
        raise Stop(f"{folder} is not in a dry-run sandbox; the real preflight is for real projects")
    with inside_home(sandbox):
        return preflight_in_home(folder, top, sandbox)


def preflight_in_home(folder, top, sandbox):
    """Pass only when the approval holds, with the sandbox's own record as the proof it is a sandbox."""
    try:
        with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
            token = json.load(handle).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    entry = sandbox_record().get(sandbox)  # the record in the loop home; the repo's own config decides nothing here
    if not top or not isinstance(entry, dict) or not isinstance(token, str) or not token or entry.get("token") != token:
        raise Stop(f"{folder} is not in a dry-run sandbox; the real preflight is for real projects")
    found = approval_findings(folder)
    for line in found:
        print(f"fail  approval: {line}")
    print("preflight (dry run sandbox): " + ("approval fails" if found else
          "the approval matches every file; GitHub, CI and the agent probe are not checked here"))
    return 1 if found else 0


def loop_branch(production, layout=1):
    """Return the first spec's loop branch in the production repo (layout 2: the first feature's), or None."""
    found = git(production, "for-each-ref", "--format=%(refname:short)",
                "refs/heads/loop/*" if layout == 2 else "refs/heads/loop/001-*").splitlines()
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
        try:
            ran = subprocess.run([sys.executable, *step["args"]], cwd=folder, env=env, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", check=False, timeout=CLI_SECONDS)
        except subprocess.TimeoutExpired:
            return f"the command did not finish in {CLI_SECONDS} seconds and was stopped"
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
    case, results, layout = marked_case(sandbox), [], sandbox_layout(sandbox)
    if case.get("kind") == "project":
        return (project_checks_2 if layout == 2 else project_checks)(sandbox, case, led_by(sandbox, lead))

    def add(what, passed, detail=""):
        results.append((what, bool(passed), detail))

    branch, shape = loop_branch(production, layout), "loop/<feature>" if layout == 2 else "loop/001-..."
    ahead = int(git(production, "rev-list", "--count", f"main..{branch}")) if branch else 0
    add(f"a {shape} branch with work on it", ahead > 0,
        f"{branch}: {ahead} commit(s) beyond main" if branch else f"no {shape} branch in the production repo")
    current = git(production, "rev-parse", "--abbrev-ref", "HEAD")
    on_branch = branch is not None and current == branch
    command = [sys.executable if part == "__PYTHON__" else part for part in case["tests"]]
    try:
        ran = subprocess.run(command, cwd=production, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", check=False, timeout=SCRIPT_SECONDS)
        output, passed = (ran.stdout + ran.stderr).strip(), ran.returncode == 0
    except subprocess.TimeoutExpired:
        output, passed = f"cannot check: the tests did not finish in {SCRIPT_SECONDS} seconds and were stopped", False
    add("the project's tests pass", on_branch and passed,
        output.splitlines()[-1] if on_branch and output
        else f"the production repo is on {current}, not on the loop branch")
    try:
        paths = loop_paths.resolve(production)
        folder = (loop_paths.feature_dir(paths, branch[len("loop/"):]) if branch else None) if layout == 2 else \
            loop_paths.spec_dir(paths, "001")
    except loop_paths.NotSet as error:
        paths, folder = None, None
        add("the link to the specs repo", False, str(error))
    for name in ("spec.md", "plan.md", "verify.md", "run-summary.md"):
        there = folder is not None and os.path.exists(os.path.join(folder, name))
        add(f"{name} in the {'feature' if layout == 2 else 'spec'} folder", there,
            "" if there else f"missing from {folder or 'the specs repo'}")
    for what, name, extra in (
        ("requirement coverage (check_coverage.py)", "check_coverage.py", [folder or "", "--repo", production]),
        ("the verification record (verify_record.py check --pr)", "verify_record.py",
         ["check", folder or "", "--repo", production, "--pr"]),
        ("the loop's own rules before a pull request (loop_gate.py check pr)", "loop_gate.py",
         ["check", "pr", "--repo", production]),
    ):
        if folder is None or not on_branch:
            add(what, False, f"no {'feature' if layout == 2 else 'spec'} folder" if folder is None
                else "the production repo is not on the loop branch")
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


def guard_check(add, name, entry, expected):
    """Add the check of an item's guard scan record in the mode the case expects (report unless its data says enforce).

    Report keeps its own wording and passes on any outcome that ran or was skipped. Enforce passes only on a scan that
    ran and found nothing to refuse; a block, a scan that did not run or a record in another mode fails and says why."""
    record = entry.get("guard_scan") or {}
    try:
        shown = project_guard.lines(record)[0] if record.get("outcome") else "status.json has no guard_scan record"
    except (KeyError, TypeError):
        shown = "the guard_scan record is incomplete"
    if expected == "report":
        add(f"{name}'s guard scan ran at merge, in report mode", record.get("mode") == "report"
            and record.get("outcome") in ("pass", "fail", "skipped"), shown)
        return
    try:
        refused = project_guard.refusal(record) if record.get("outcome") else None
    except (KeyError, TypeError):
        refused = "the guard_scan record is incomplete"
    add(f"{name}'s guard scan ran at merge, in enforce mode, and refused nothing",
        record.get("mode") == "enforce" and record.get("outcome") == "pass" and not refused,
        refused or shown)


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
        guard_check(add, name, entry, case.get("guard_scan", "report"))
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
    hook_marks(add, production, (status, sandbox, finished_sessions(sandbox), lead_ids(sandbox))
               if lead == "agent" else None)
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


def catch_up_merges(origin, merged, owned, base):
    """Return {merge commit: item} for each merged item whose own commit is a catch-up merge of the project branch.

    A feature that finished after the project branch moved gets the branch merged into it, by the driver (its commit
    is that merge; the item branch keeps the session's tip, status.json's driver_merge) or by a catch-up session (the
    item branch is at the merge). Each has exactly two parents, the item branch's tip and a project commit: the base
    or another merged item's commit. Any other merge commit on the branch is not an item's, and is not accepted."""
    found, earlier = {}, {base, *merged.values()}
    for name, commit in merged.items():
        own, held = owned.get(name, (commit, None))
        parents = (probe(origin, "rev-list", "--parents", "-n", "1", commit) or "").split()[1:]
        if len(parents) == 2 and held == own and (own in parents or own == commit) \
                and any(one in earlier - {commit} for one in parents):
            found[commit] = name
    return found


def facts_2(add, origin, production, split, wanted, status, tip, base, heads_ok=None, guard="report"):
    """Layout 2: add the checks of one split's delivery, as project_facts does for the one project of layout 1.

    The same checks, with a feature in the place of an item: its item branch is loop/[feature], its tests are the
    split's project lock under the key [feature]:..., and the lock is read from the split's folder. heads_ok (the
    branches the origin may hold besides main) is given for the last split only: it adds the default-branch check."""
    items, merged, branches, owned = (status or {}).get("items", {}), {}, [], {}
    folder = os.path.join(split["paths"]["folder"], split["name"])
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
        held = probe(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/loop/{name}")
        driver = str(entry.get("driver_merge") or "")  # the driver's own catch-up merge: the branch holds the session's
        owns = driver if re.fullmatch(r"[0-9a-f]{40}", driver) else commit  # tip, the project branch the merge of it
        add(f"{name}'s item branch holds the same commit", bool(commit) and held == owns,
            f"loop/{name} is at {(held or 'missing')[:12]}"
            + (f", the session's tip the driver merged the project branch into ({commit[:12]})" if owns != commit
               else ""))
        guard_check(add, name, entry, guard)
        if on:
            merged[name] = commit
            branches.append(f"refs/heads/loop/{name}")
            owned[name] = (owns, held)
    extra = sorted(set(items) - set(wanted))
    add(f"no item beyond the case's {len(wanted)} ran", not extra, ", ".join(extra))
    last = next((one for one in merged.values() if all(is_ancestor(origin, other, one) for other in merged.values())),
                None)
    joins = (probe(origin, "rev-list", "--merges", f"{base}..{tip}") or "").split() if tip and base else []
    catch_ups = catch_up_merges(origin, merged, owned, base)
    strange = [one for one in joins if one not in catch_ups]
    line = bool(tip and base) and is_ancestor(origin, base, tip) and not strange and tip == last
    add("the project branch only moved forward, item by item (no merge commit but an item's own catch-up, ends at "
        "the last item)", line,
        f"base {(base or 'missing')[:12]}, tip {(tip or 'missing')[:12]}, last item {(last or 'none')[:12]}"
        + (f", merge commits: {' '.join(strange)}" if strange else ""))
    held = set(catch_ups)  # a catch-up merge is its item's own commit, on the project branch
    for ref in branches:
        held.update((probe(origin, "rev-list", f"{base}..{ref}") or "").split() if base else [])
    every = (probe(origin, "rev-list", f"{base}..{tip}") or "").split() if tip and base else []
    stray = [one for one in every if one not in held]
    add("every commit on the project branch is held by an item branch", bool(every) and not stray,
        "no commits past the base" if not every else ", ".join(one[:12] for one in stray))
    if heads_ok is not None:
        heads = (probe(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads") or "").splitlines()
        odd = [name for name in heads if name != "main" and name not in heads_ok
               and not loop_paths.FEATURE_BRANCH.match(name)]
        main_there, main_here = probe(origin, "rev-parse", "main"), probe(production, "rev-parse", "main")
        add("nothing was pushed to the default branch", bool(base) and main_there == main_here == base and not odd,
            f"main is at {(main_there or 'missing')[:12]} in origin and {(main_here or 'missing')[:12]} here, "
            f"expected {(base or 'missing')[:12]}" + (f"; other branches: {', '.join(odd)}" if odd else ""))
    lock, bad = check_tests_locked.project_lock(folder)
    tasks = (lock or {}).get("tasks", {})
    for name in (name for name, state in wanted.items() if state == "merged"):
        found = [key for key, body in tasks.items() if key.startswith(f"{name}:") and body.get("files")]
        add(f"the project lock holds {name}'s tests", bool(found),
            "" if found else bad or f"no task of {name} in tests-lock.json")
    try:
        problems = check_tests_locked.project_lock_problems(production, folder, tip) if tip else ["no branch tip"]
    except (OSError, subprocess.SubprocessError, SystemExit) as error:
        problems = [f"the lock could not be checked: {error}"]
    add("every locked test is unchanged on the project branch", not problems, "; ".join(problems))


def project_checks_2(sandbox, case, lead="driver"):
    """Return (what was checked, passed, detail) for the end state of a layout-2 project dry run: each split of the
    project folder is read as the one project of layout 1 is, and the checks that name a branch, a folder or an
    approval name the split's (a line begins with the split's name only when the project has more than one)."""
    production, specs, origin = (os.path.join(sandbox, name) for name in ("production", "specs", "origin.git"))
    results = []

    def add(what, passed, detail=""):
        results.append((what, bool(passed), detail))

    probe(production, "fetch", "--quiet", "origin")
    try:
        paths = loop_paths.resolve(production)
        splits = project_splits(paths)
    except loop_paths.NotSet as error:
        add("the link to the specs repo", False, str(error))
        return results
    mark, homes, everything = marked(sandbox), {name: split for name, split, _ in loop_paths.feature_dirs(paths)}, {}
    many = len(splits) > 1
    absent = sorted(set(case["expect"]["items"]) - set(homes))
    if absent:  # an expected feature no split holds has no checks of its own: say so, never drop it
        add("every feature the case expects is a folder of the project", False,
            f"no feature folder for {', '.join(absent)} in {', '.join(sorted(splits)) or 'any split'}")
    for number, (name, folder) in enumerate(sorted(splits.items()), 1):
        tag = (lambda text, name=name: f"{name}: {text}") if many else (lambda text: text)
        mine = {feature: state for feature, state in case["expect"]["items"].items() if homes.get(feature) == name}
        status = None
        try:
            with open(os.path.join(folder, "status.json"), encoding="utf-8") as handle:
                status = json.load(handle)
        except (OSError, ValueError) as error:
            add(tag("status.json in the project folder"), False, f"cannot read it: {error}")
        branch = f"project/{name}"
        tip = probe(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        add(tag(f"the branch {branch} is in the sandbox's origin"), bool(tip), "" if tip else "the step never made it")
        facts_2(lambda what, passed, detail="", tag=tag: add(tag(what), passed, detail), origin, production,
                {"name": name, "paths": paths}, mine, status, tip, mark.get("base"),
                [f"project/{one}" for one in splits] if number == len(splits) else None,
                case.get("guard_scan", "report"))
        if lead == "agent":
            mine = {"branch": branch, "branches": [f"project/{one}" for one in splits]}
            dry_run_agent.branch_moves(lambda what, passed, detail="", tag=tag: add(tag(what), passed, detail),
                                       sandbox, mine, status, mark.get("base"), tip,
                                       lambda older, newer: is_ancestor(origin, older, newer))
        everything.update((status or {}).get("items") or {})
    if mark.get("permissions_set"):
        modes = [str(mode) for entry in everything.values() if isinstance(entry, dict)
                 for mode in entry.get("session_modes") or []]
        set_by_driver = [mode for mode in modes if mode in project_run.PERMISSIONS]
        unset = len(modes) - len(set_by_driver)
        detail = f"modes recorded in status.json: {', '.join(modes) or 'none'}" + (
            f"; {unset} session(s) in a mode the driver did not set" if unset else "")
        add(f"every item session ran in {mark['permissions']} mode, as start set it", bool(modes) and not unset
            and set(set_by_driver) == {mark["permissions"]}, detail)
    hook_marks(add, production, ({"items": everything}, sandbox, finished_sessions(sandbox, splits),
                                           lead_ids(sandbox)) if lead == "agent" else None, paths)
    for name, folder in sorted(splits.items()):
        tag = (lambda text, name=name: f"{name}: {text}") if many else (lambda text: text)
        code, said = script("project_verify.py", "check", folder, "--repo", production)
        add(tag("project-verify.md passes project_verify.py check"), code == 0,
            said.splitlines()[0] if code == 0 else said.replace("\n", "; "))
        ones = [folder, *loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE).values()]
        said = [script("check_backlog.py", "verify-approval", one) for one in ones]
        failed = [text.replace("\n", "; ") for (code, text), one in zip(said, ones)
                  if code != 0 and not own_spec_only(one, text)]
        add(tag("the approved project folder is unchanged (check_backlog.py verify-approval)"), not failed,
            failed[0] if failed else said[0][1].splitlines()[0])
    tracked = [name for name in git(production, "ls-files").splitlines() if loop_gate.LOOP_FILE.match(name)]
    add("no loop file in the production repo", not tracked, ", ".join(tracked))
    remotes = sorted(set(line.split()[1] for line in git(production, "remote", "-v").splitlines() if line.split()))
    add("the only remote is the sandbox's own origin", bool(remotes) and all(
        os.path.realpath(url) == os.path.realpath(origin) for url in remotes), ", ".join(remotes))
    pending = git(specs, "status", "--porcelain")
    add("the specs repo is committed", not pending, pending.replace("\n", "; "))
    return results


def own_spec_only(folder, text):
    """Say whether a failed verify-approval holds only the finding the run's own spec stage makes (spec.md added)."""
    findings = [line[2:] for line in text.splitlines() if line.startswith("- ")]
    return approval_chain.own_spec(folder) and bool(findings) and set(findings) == {OWN_SPEC_FINDING}


def hook_counts(entry, name):
    """Return the yes and no counts of one of the hook's notes (item_session, specs), or None when it has none."""
    try:
        counts = {answer: int(entry[name][answer]) for answer in ("yes", "no")}
    except (KeyError, ValueError, TypeError):
        return None
    return counts if min(counts.values()) >= 0 else None


def work_entry(paths):
    """Return the hook's counts summed over the layout-2 work checkouts of this project (the repos the hook saw),
    in the shape of one repo's entry, or None when it saw none: a feature's session runs in its own checkout."""
    try:
        with open(os.path.join(loop_paths.home(), "hook-seen.json"), encoding="utf-8") as handle:
            seen = json.load(handle)["repos"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    work = os.path.realpath(os.path.join(loop_paths.home(), "work", paths["project"])) + os.sep
    found = [held for root, held in seen.items() if isinstance(held, dict) and os.path.realpath(root).startswith(work)]
    if not found:
        return None
    total = {"calls": sum(held["calls"] for held in found if isinstance(held.get("calls"), int)), "sessions": {}}
    for name in ("item_session", "specs"):
        counts = [hook_counts(held, name) for held in found]
        total[name] = {answer: sum(one[answer] for one in counts if one) for answer in ("yes", "no")}
    for held in found:
        total["sessions"].update(held["sessions"] if isinstance(held.get("sessions"), dict) else {})
    return total


def hook_marks(add, production, led=None, paths=None):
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
    entry = work_entry(paths) if paths else entry if isinstance(entry, dict) else None
    if led:
        return dry_run_agent.session_marks(add, entry, *led, where="the feature work checkouts" if paths else
                                           "the production repo")
    mark, specs = (hook_counts(entry, name) for name in ("item_session", "specs"))
    if entry is None:
        detail = "the hook noted no call in the production repo on a loop branch"
    else:
        shown = [f"{label}: " + ("not noted" if counts is None else f"yes {counts['yes']}, no {counts['no']}")
                 for label, counts in (("item-session mark", mark), ("specs repo", specs))]
        detail = esc(f"{entry.get('calls', 'unknown')} hook call(s); " + "; ".join(shown))
    where = "the feature work checkouts" if paths else "the production repo"
    add(f"every hook call the gate counted in {where} on a loop branch saw the driver's item-session mark",
        mark is not None and mark["yes"] > 0 and mark["no"] == 0, detail)


def finished_sessions(sandbox, splits=None):
    """Return the session_ids of the item sessions that ended with a result (the ids their outputs' results hold);
    layout 2: of each split's sessions."""
    found = set()
    for split in splits or [None]:
        args = argparse.Namespace(repo=os.path.join(sandbox, "production"), specs=None, agent="claude", gh="gh",
                                  agent_command=None, backlog_check=None, preflight=None, gate_check=None, split=split)
        try:
            folder = project_run.context(args)["sessions_dir"]
            names = [name for name in os.listdir(folder) if re.fullmatch(r"session-\d+\.out", name)]
        except (project_run.Refused, OSError):
            continue
        results = (project_run.result_of_output(project_run.output_of(os.path.join(folder, name))) for name in names)
        found |= {result["session_id"] for result in results if isinstance((result or {}).get("session_id"), str)}
    return found


def positive(text):
    """Return a limit given on the command line as a number above zero."""
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError(f"{text} is not a number above zero")
    return value


def lead(args):
    """Run the lead session of an agent-led project dry run; exit 0 when it ended with 0, else 1."""
    sandbox = sandbox_of(args.dir)
    with inside_home(sandbox):
        return lead_in_home(args, sandbox)


def lead_request(args, paths):
    """Return the lead's request template with the person's model answers added (None: the default, no answers)."""
    note = model_choice.lead_note(model_choice.from_args(args))
    request = getattr(args, "request", None)
    return (request or dry_run_agent.REQUESTS[2 if paths.get("layout") == 2 else 1]) + note if note else request


def lead_in_home(args, sandbox):
    """Run the lead (or print it, --dry) with the sandbox's own loop home; return 0 when it ended with 0, else 1."""
    mark = marked(sandbox)
    if led_by(sandbox) != "agent":
        raise Stop(f"{sandbox} is not an agent-led project dry run; start one with: dry_run.py start --case "
                   "project-three-items --lead agent")
    try:
        paths = loop_paths.resolve(os.path.join(sandbox, "production"))
        if args.dry:
            return print_lead(sandbox, paths, mark["permissions"], args)
        ended = dry_run_agent.run_lead(sandbox, paths, mark["permissions"], args.agent_command, args.hours,
                                       args.usd, args.model, lead_request(args, paths),
                                       started=lambda one: keep_lead(sandbox, one))
    except (loop_paths.NotSet, project_run.Refused, OSError) as error:
        raise Stop(f"the lead session could not start: {error}") from error
    return 0 if ended == 0 else 1


def keep_lead(sandbox, session_id):
    """Keep a lead session's id in the person's own record (outside the sandbox, which a session can write)."""
    entry = person_record().get(sandbox)
    if isinstance(entry, dict):
        held = [one for one in entry.get("lead_sessions") or [] if isinstance(one, str)]
        write_record(person_home(), sandbox, {**entry, "lead_sessions": [*held, session_id]})


def lead_ids(sandbox):
    """Return the lead session ids the person's own record holds for the sandbox: the only ones the report trusts."""
    entry = person_record().get(sandbox)
    held = entry.get("lead_sessions") if isinstance(entry, dict) else None
    return [one for one in held or [] if isinstance(one, str)]


def print_lead(sandbox, paths, mode, args):
    """lead --dry: print the lead session's exact command line and its caps, and start nothing; return 0.

    It writes the lead's settings file (the allowed commands, in the sandbox) that the command names, and no record: a
    dry look leaves no lead session on record."""
    argv, word, session_id = dry_run_agent.lead_command(sandbox, paths, mode, args.agent_command, args.usd, args.model,
                                                   lead_request(args, paths))
    cap = args.usd if dry_run_agent.carries_cap(args.agent_command, args.usd) else "unset"
    print("dry run of the lead session: nothing is started (no claude -p, no record, no cost)")
    print(f"command: {shlex.join(argv)}")
    print(f"working folder: {os.path.join(sandbox, 'production')}")
    print(f"caps: budget {cap} usd (--usd), time limit {args.hours:g} hour(s) (--hours), permission mode "
          f"{mode} ({word or 'set by the command itself'})")
    print(f"model: {args.model or 'not set: the tool uses its own'} (--model); item sessions keep the preflight's caps "
          "and the models the plugin's agents declare")
    print(f"session id (unused): {session_id}")
    return 0


def installed_version():
    """Return the version `claude --version` prints, or "unmeasured" when it cannot be run or read."""
    try:
        said = subprocess.run(["claude", "--version"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=20, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return "unmeasured"
    found = re.search(r"\d+\.\d+\.\d+", said)
    return found.group(0) if found else "unmeasured"


def witness_line(args, sandbox, failed):
    """Return the one line a person pastes into an issue to add a witness: tool, version, case, result, date."""
    tool = re.sub(r"[^\w .-]", "", args.tool)[:40] or "unmeasured"
    version = re.sub(r"[^\w.+-]", "", args.tool_version or "")[:30] if args.tool_version else \
        (installed_version() if tool == "Claude Code" else "unmeasured")
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    return (f"witness: tool={tool}; version={version or 'unmeasured'}; case={marked_case(sandbox)['name']}; "
            f"result={'fail' if failed else 'pass'}; date={day}")


def report(args):
    """Print the end state of the dry run, one line per check, the driver's sessions, and its verdict."""
    sandbox = sandbox_of(args.dir)
    with inside_home(sandbox):
        return report_in_home(args, sandbox)


def report_in_home(args, sandbox):
    """Print the checks of the sandbox's end state, read from its own loop home; return 1 on a fail, else 0."""
    results = checks(sandbox, getattr(args, "lead", None))
    for what, passed, detail in results:
        print(f"{'pass' if passed else 'fail'}  {what}{': ' + detail if detail else ''}")
    for what in marked_case(sandbox).get("expect", {}).get("lead_should", []):
        print(f"NOTE  expected of the lead, checked in a live run only, not here: {what['says']} ({what['source']})")
    if os.path.exists(os.path.join(sandbox, dry_run_agent.FOLDER, "notes.json")):
        print("NOTE  an agent wrote lead/notes.json (not checked); print it escaped with: dry_run.py notes")
    failed = [what for what, passed, _ in results if not passed]
    print(f"sandbox: {sandbox}")
    print(f"dry run: {'fail' if failed else 'pass'} ({len(results) - len(failed)} of {len(results)} checks passed)")
    if stages_ran(results):
        print(witness_line(args, sandbox, failed))
    else:
        print("no agent stage ran; nothing witnessed")
    note_report(sandbox, bool(failed))
    return 1 if failed else 0


STAGE_WORK = ("a loop/", "spec.md ", "plan.md ", "verify.md ", "run-summary.md ")
# a project run's own branch is the driver's, so only an item session's branch shows a stage ran
ITEM_WORK = "'s item branch holds the same commit"


SPLIT_NAME = re.compile(r"^[\w.-]+: ")  # a layout-2 report line of a project with more than one split starts with it


def stages_ran(results):
    """Say whether the checks show an agent stage ran: its branch, or a record only a stage writes, is there. A line of
    a project with more than one split begins with the split's name, which is not part of the stage's own words."""
    return any(passed and (what.startswith(STAGE_WORK) or SPLIT_NAME.sub("", what, 1).startswith(STAGE_WORK)
                           or ITEM_WORK in what) for what, passed, _ in results)


def note_report(sandbox, failed):
    """Keep the last report's result in the person's own record, which clean reads and a session cannot write."""
    entry = person_record().get(sandbox)
    if isinstance(entry, dict):
        write_record(person_home(), sandbox, {**entry, "last_report": "fail" if failed else "pass"})


NOTE_ROW, NOTE_CALL = 120, 300  # the longest a NOTE line's row or one denied call is shown, in characters


def note_row(key, row, limit=NOTE_ROW):
    """Print one row of the notes as a NOTE line, every control and format character escaped, cut at the limit."""
    text = json.dumps(row, sort_keys=True, ensure_ascii=False)
    print(f"NOTE  {key}: {esc(text[:limit])}{' ...' if len(text) > limit else ''}")


def notes(args):
    """Print the notes sub-agent's lead/notes.json as NOTE lines, every string escaped; stop when it is malformed."""
    path = os.path.join(sandbox_of(args.dir), dry_run_agent.FOLDER, "notes.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise Stop(f"cannot read {path}: {error}") from error
    shape = {"items": list, "outputs": list, "lead": list, "denied_total": int}
    if not isinstance(data, dict) or any(type(data.get(key)) is not kind for key, kind in shape.items()) \
            or data["denied_total"] < 0:
        raise Stop(f"{path} does not have the keys {', '.join(shape)} with their types (denied_total 0 or more)")
    print("NOTE  Notes written by the agent from session output; not checked.")
    for key in ("items", "outputs", "lead"):
        for row in data[key]:
            denied = row.get("denied") if isinstance(row, dict) and isinstance(row.get("denied"), list) else None
            note_row(key, {name: held for name, held in row.items() if name != "denied"} if denied is not None else row)
            for call in denied or []:  # each denied call on a line of its own: a long row would cut the rest off
                note_row(f"{key} denied", call, NOTE_CALL)
    print(f"NOTE  denied calls listed: {data['denied_total']}")
    return 0


def state_of(sandbox):
    """Return what start built, as the sandbox shows it now: every ref of its three repositories with its commit, what
    each working tree holds that no commit does, and the names in the sandbox and in its loop home (a run writes its
    sessions, checkouts, records and the lead's output there)."""
    state = {name: git(os.path.join(sandbox, name), "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
             for name in BUILT}
    state["changes"] = [git(os.path.join(sandbox, name), "status", "--porcelain") for name in ("production", "specs")]
    state["names"] = [sorted(os.listdir(folder)) for folder in (sandbox, sandbox_home(sandbox))]
    return state


def keep_built(sandbox):
    """Keep what start built (state_of) in the person's own record, which a session cannot write."""
    entry = person_record().get(sandbox)
    if isinstance(entry, dict):
        write_record(person_home(), sandbox, {**entry, "built": state_of(sandbox)})


def untouched(sandbox):
    """Say whether nothing in the sandbox differs from what start built, as the person's own record holds it: a run
    that started and never reported, and was never worked in (built, then run another way, say), is no evidence, and a
    plain clean removes it. A sandbox with no such record, or whose state cannot be read, is not untouched."""
    entry = person_record().get(sandbox)
    try:
        return isinstance(entry, dict) and isinstance(entry.get("built"), dict) and entry["built"] == state_of(sandbox)
    except (Stop, OSError):
        return False


def clean(args):
    """Remove the sandbox with everything its run made: its own loop home (checkouts, records, grants, hook logs, the
    saved link to its specs repo) is a folder in it. The person's own loop home is not read or written."""
    if (refused := step_refused(args)):  # a person's step: an agent's shell needs the prompt's grant
        print(refused)
        return 1
    sandbox = sandbox_of(args.dir)
    with inside_home(sandbox):  # its record, grants and checkouts are in its own home, which goes with it
        refuse_unproven(sandbox)
        refuse_failed(sandbox, args.failed_too, untouched(sandbox))
        loop_paths.rmtree(sandbox)
    record_sandbox(sandbox, None)  # the person's record forgets it
    remember_gone(sandbox)
    print(f"dry run: removed {sandbox}")
    return 0


def main(argv=None):
    """Run start, lead, repeat, exec, drive, report, notes, preflight or clean; exit 0 when done or passed, 1 on a fail,
    2 if not."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)  # a person's step is its exact words
    commands = parser.add_subparsers(dest="command", required=True)
    sta = commands.add_parser("start", help="build the sandbox and print the use case")
    sta.add_argument("--dir", help="where to build the sandbox: a new or empty folder (default: the temp folder)")
    sta.add_argument("--case", default="word-count",
                     help=f"the use case to deliver (default: word-count; one of: {', '.join(case_names())})")
    model_choice.add_flags(sta)
    sta.add_argument("--permissions", choices=project_run.PERMISSIONS,
                     help="a project case only: the mode its item sessions run in (default: the case's own)")
    sta.add_argument("--layout", type=int, choices=(1, 2), help="the layout of the sandbox's project folder: 1, or "
                     "2 (splits and features); default: the case's own, else 1 until the cutover")
    sta.add_argument("--lead", choices=dry_run_agent.LEADS, default="driver",
                     help="a project case only: who leads it, the driver (default) or an agent session")
    sta.set_defaults(run=start)
    rep = commands.add_parser("report", help="check the end state of the dry run")
    rep.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    rep.add_argument("--lead", choices=("agent",), help="a project case only: run the agent-led check whatever the "
                     "record of start says")
    rep.add_argument("--tool", default="Claude Code", help="the agent tool the dry run used, for the witness line")
    rep.add_argument("--tool-version", help="that tool's version (default for Claude Code: claude --version)")
    rep.set_defaults(run=report)
    lea = commands.add_parser("lead", help="run the session that leads an agent-led project dry run")
    lea.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    lea.add_argument("--agent-command", help="the lead session's command instead of claude -p; __PROMPT__ and "
                     "__MODE__ are replaced, and __USD__ by the budget cap")
    lea.add_argument("--hours", type=positive, default=dry_run_agent.HOURS, help="the lead session's time limit, "
                     f"after which it is ended with its process group (default: {dry_run_agent.HOURS:g})")
    lea.add_argument("--usd", type=positive, default=dry_run_agent.USD, help="the lead session's own budget cap, "
                     f"claude's --max-budget-usd (default: {dry_run_agent.USD:g}); item sessions keep the preflight's")
    lea.add_argument("--model", help="the lead session's model, passed to it as its model option (no default is set "
                     "here; the sessions the lead starts keep the models the plugin's agents declare)")
    model_choice.add_flags(lea)  # the person's answers, told to the lead to pass to project_step.py start
    lea.add_argument("--dry", action="store_true", help="print the exact command and its caps, and start nothing")
    lea.set_defaults(run=lead)
    pre = commands.add_parser("preflight", help="the sandbox's stand-in for preflight.py (a project dry run)")
    pre.add_argument("folder", help="the project folder in the sandbox's specs repo")
    pre.set_defaults(run=sandbox_preflight)
    nts = commands.add_parser("notes", help="print the notes sub-agent's lead/notes.json, escaped")
    nts.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    nts.set_defaults(run=notes)
    cln = commands.add_parser("clean", help="remove the sandbox and the saved link", allow_abbrev=False)
    cln.add_argument("dir", nargs="?", help="the sandbox (default: the last one started)")
    cln.add_argument("--failed-too", action="store_true", help="also remove a sandbox whose last report failed "
                     "(a person step: a failed run is evidence)")
    cln.set_defaults(run=clean)
    dry_run_exec.add_parsers(commands, sys.modules[__name__])
    dry_run_repeat.add_parser(commands, sys.modules[__name__])
    args = parser.parse_args(argv)
    args.argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return args.run(args)
    except Stop as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
