"""Check that everything a project run needs is in place before it starts; print one PASS, FAIL or SKIP line each."""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

import check_backlog
import gate_unread
import loop_gate
import loop_paths
import project_run
import select_checks
import suite_clone
from loop_md import console_replace, section, split_command

HERE = os.path.dirname(os.path.abspath(__file__))
COMMANDS = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
            "Rule tests")
PROBE_BRANCH = "loop/000-preflight-probe"
PROBE = ("Run this one shell command exactly once, reply with its output and nothing else, and change nothing: "
         "git $(echo status)")
REFUSED = "engineering loop: refused"
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
REPO_NAME = re.compile(r"^[\w.-]+/[\w.-]+$")
NAME = re.compile(r"^([A-Z][A-Z0-9_]{1,63})(?:\s*\([^()]*\))?$")
WORDS = re.compile(r"^[A-Za-z]+(?: [A-Za-z]+)+$")
NOT_RUN = "approval invalid, not run"
GATED = (6, 7, 11)
MAX_TURNS = ("--max-turns", "4")
DUMMY_PUSH = "https://127.0.0.1:9/unreachable.git"
VERSION = re.compile(r"\d+(?:\.\d+)*")
LATER = project_run.LATER
NEEDED = (("git add",), ("git commit",), ("git checkout", "git switch"), ("git fetch",), ("git push",),
          ("git rev-parse",))


FLOW_PLAIN = re.compile(r"(?:[^\s,\[\]{}:#'\"]|:(?=[^\s,\[\]{}]))(?:[^,\[\]{}:]|:(?=[^\s,\[\]{}]))*")


class CouldNot(Exception):
    """The check could not run at all: exit 2."""


class Unreadable(ValueError):
    """A workflow's events are written in a shape the reader cannot interpret: whether it runs is indeterminate."""


def raw(text, label):
    """Return a preflight.md line's value without its comment, or None when the line is missing."""
    return project_run.field(text, label)


def plain(value):
    """Return a value without the brackets and backticks of a template placeholder."""
    return (value or "").strip("[]` ").strip()


def unnamed(value):
    """Say whether a list line names nothing: empty, none, or a template placeholder."""
    return plain(value).lower() in ("", "none", "n/a", "-") or plain(value).lower().startswith(("name,", "names only"))


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


NO_LIMIT = 10 ** 8  # seconds: a call with no timeout still goes through the same bounded wait


def run(argv, cwd, timeout=120, env=None, shell=False):
    """Run a command with no input in its own process group; return (exit code, output), or (None, the reason). A
    `timeout` of None is no limit."""
    wait = NO_LIMIT if timeout is None else timeout
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    made = set(loop_paths.SNAPSHOTS)
    if not shell:
        try:  # git and programs run in a specs repo: loop_paths' rules; git runs on a snapshot of the repo's git folder
            with loop_paths.within_deadline(timeout):  # the lock wait counts against this call's own limit
                argv, env = loop_paths.harden(argv, cwd, env, snapshot="lenient")
        except loop_paths.NotSet as error:
            return None, str(error)
        except subprocess.TimeoutExpired:
            return None, f"it did not finish in {timeout} seconds"
    end, finished = loop_paths.ender(made), []
    try:
        try:
            process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True,
                                       encoding="utf-8", errors="replace", env=env, shell=shell,
                                       **flags)
        except FileNotFoundError:
            return None, f"{argv if shell else argv[0]} is not installed"
        except OSError as error:
            return None, error.strerror or "it could not start"
        try:
            out, _ = project_run.communicate(process, wait)
        except subprocess.TimeoutExpired:
            project_run.end_group(process)
            try:
                process.communicate(timeout=project_run.GRACE)
            except subprocess.TimeoutExpired:
                pass
            return None, f"it did not finish in {timeout} seconds"
        project_run.end_group(process, grace=False)
        finished.append(True)
        return process.returncode, out
    finally:
        try:
            end(bool(finished))
        except loop_paths.NotSet:
            pass  # a read-only question: what the snapshot would have synced is dropped


GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
PART = re.compile(r"[A-Za-z0-9_.-]+")


def gh_json(gh, path):
    """Return the parsed answer of `gh api <path>`, or None when GitHub could not be asked."""
    try:
        result = subprocess.run([gh, "api", path], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def required_by_branch(answer):
    """Return the checks classic protection requires, as (name, app id or None); None when malformed."""
    if not isinstance(answer, dict):
        return None
    protection = answer.get("protection")
    if protection is None:
        return []
    if not isinstance(protection, dict):
        return None
    required = protection.get("required_status_checks")
    if required is None:
        return []
    if not isinstance(required, dict):
        return None
    listed = [required.get(name) for name in ("contexts", "checks")]
    if any(value is not None and not isinstance(value, list) for value in listed):
        return None
    if required.get("enforcement_level", "off") == "off":
        return []
    checks = {(str(name), None) for name in listed[0] or []}
    for item in listed[1] or []:
        if not isinstance(item, dict) or not isinstance(item.get("context"), str):
            return None
        app = item.get("app_id")
        checks.add((item["context"], app if isinstance(app, int) and app > 0 else None))
    return sorted(checks, key=str)


def required_by_rules(answer):
    """Return the checks each required-checks rule lists, as (name, app id or None); None when malformed."""
    if not isinstance(answer, list) or not all(isinstance(rule, dict) for rule in answer):
        return None
    found = []
    for rule in answer:
        if rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            return None
        required = (parameters or {}).get("required_status_checks")
        if required is not None and not isinstance(required, list):
            return None
        checks = []
        for item in required or []:
            if not isinstance(item, dict) or not isinstance(item.get("context"), str):
                return None
            app = item.get("integration_id")
            checks.append((item["context"], app if isinstance(app, int) and app > 0 else None))
        found.append(checks)
    return found


def requires_checks(key, branch):
    """Return (True, None) when GitHub requires at least one status check on a branch, else (False, the reason)."""
    repo = GITHUB.match(key)
    if not repo and os.path.isabs(key):  # project_key returns the repo's path when it has no origin
        return False, "no remote: the repo has no usable origin, so GitHub was not asked"
    if not repo or not all(PART.fullmatch(part) and set(part) != {"."} for part in repo.groups()):
        return False, "the origin remote is not a github.com repository GitHub can be asked about"
    gh = shutil.which("gh")
    if gh is None:
        return False, "no gh: the gh command is not on PATH, so GitHub was not asked"
    base = "repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repo.groups())
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{quoted}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{quoted}"))
    if by_branch is None or by_rules is None:
        return False, f"GitHub could not be asked about the required checks on {branch}"
    if by_branch or any(by_rules):
        return True, None
    return False, f"GitHub requires no status check on {branch}"


def approve_hint():
    """Return what a person runs to approve a project folder again."""
    return f"python3 {os.path.join(HERE, 'check_backlog.py')} approve <project folder> --by <name>"


def check_approval(ctx):
    """Check 1: the approval matches every file of the project folder."""
    try:
        found = check_backlog.approval_findings(ctx["folder"])
    except ValueError as error:
        return "FAIL", f"{error}; a person must approve the project: {approve_hint()}"
    if found:
        return "FAIL", "; ".join(found) + f"; a person must read the change and approve again: {approve_hint()}"
    return "PASS", "approval.json matches every file of the project folder"


def no_gh(ctx):
    """Say whether the default `gh` is absent from PATH; a `--gh` the person named that fails is not this."""
    return ctx["gh"] == ["gh"] and shutil.which("gh") is None


def no_origin(repo):
    """Say what is missing when origin is: 'no remote' for a repo with none, else 'no origin remote'."""
    return "no remote" if not (loop_paths.git(repo, "remote") or "").split() else "no origin remote"


def check_repo(ctx):
    """Check 2: git and gh work, origin is the production repo named, and the default branch is the one named."""
    repo, text = ctx["root"], ctx["pre"]
    named, default = plain(raw(text, "Production repo")), plain(raw(text, "Default branch")) or "main"
    if not REPO_NAME.match(named) or named == "owner/name":
        return "FAIL", "'Production repo:' in preflight.md is not owner/name; a person must correct it and approve"
    url = loop_paths.git(repo, "remote", "get-url", "origin")
    if url is None and no_gh(ctx):
        return "SKIP", (f"not run: {no_origin(repo)} and no gh, so neither origin nor GitHub was asked about "
                        f"{named}; add origin and install gh to run this check")
    if url is None:
        return "FAIL", f"the clone has no origin remote; a person must add it: git remote add origin <url of {named}>"
    key = loop_paths.project_key(repo)
    if not loop_paths.same_repo(named, key):
        return "FAIL", f"origin is {key}, not {named}; a person must point origin at {named} or correct preflight.md"
    owner, name = named.split("/")
    if not (SAFE.match(owner) and SAFE.match(name)):
        return "FAIL", "'Production repo:' in preflight.md has characters a repo name cannot; a person must fix it"
    without_gh = no_gh(ctx)
    asked = ["api", f"repos/{owner}/{name}", "--jq", ".full_name"]
    code, why = (0, "") if without_gh else run([*ctx["gh"], *asked], repo, 60)
    if code is None:
        return "FAIL", f"gh does not work ({why}); a person must install the GitHub CLI and run: gh auth login"
    if code != 0:
        return "FAIL", f"gh cannot read {named}; a person must run gh auth login, or give gh access to that repo"
    head, branches, why = remote_heads(repo, default)
    if why:
        return "FAIL", f"git cannot read origin ({why}); a person must check the remote and their access to it"
    if head is not None and head != default:
        return "FAIL", f"origin's default branch is {head}, not {default}; correct preflight.md"
    if default not in branches:
        return "FAIL", (f"origin has no branch {default}; a person must push {default} to origin (a new repository "
                        "pushes its first commit), or correct 'Default branch:' in preflight.md")
    if without_gh:
        return "SKIP", (f"not run: no gh, so GitHub was not asked whether {named} is readable; git reads origin {key}, "
                        f"default branch {default}")
    return "PASS", f"git works, gh is signed in, origin is {key}, default branch {default}"


def remote_heads(repo, default):
    """Return (origin's HEAD branch or None, {branch: tip} of origin's default branch, why it could not be read).

    It asks origin itself: a local remote-tracking ref can outlive the branch it tracked."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    code, out = run(["git", "-C", repo, "ls-remote", "--symref", "origin", "HEAD", f"refs/heads/{default}"],
                    repo, 60, env=env)
    if code is None:
        return None, {}, out
    if code != 0:
        lines = out.strip().splitlines()
        return None, {}, lines[-1] if lines else f"git ls-remote exited {code}"
    head, branches = None, {}
    for line in out.splitlines():
        found = re.match(r"^ref: refs/heads/(\S+)\tHEAD$", line)
        listed = re.match(r"^([0-9a-f]{40,64})\trefs/heads/(\S+)$", line)
        head = found.group(1) if found else head
        branches.update({listed.group(2): listed.group(1)} if listed else {})
    return head, branches, ""


def check_specs(ctx):
    """Check 3: the specs repo is a git repo outside the production repo, has a remote, and a push to it would work."""
    top = loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel")
    if top is None:
        return "FAIL", "the project folder is not inside a git repo; a person must put it in the specs repo"
    top, root = os.path.realpath(top), ctx["root"]
    if top == root or top.startswith(root + os.sep):
        return "FAIL", f"the specs repo {top} is inside the production repo; a person must move it outside"
    remotes = (loop_paths.git(top, "remote") or "").split()
    if not remotes and no_gh(ctx):
        return "SKIP", "not run: no remote and no gh; the specs repo stays on this machine until a remote is added"
    if not remotes:
        return "FAIL", "the specs repo has no remote; a person must add one: git remote add origin <url>"
    remote = "origin" if "origin" in remotes else remotes[0]
    branch = loop_paths.git(top, "symbolic-ref", "--short", "HEAD")
    if not branch:
        return "FAIL", "the specs repo has no branch checked out; a person must check one out"
    code, _ = run(["git", "-C", top, "push", "--dry-run", remote, f"HEAD:refs/heads/{branch}"], top, 120)
    if code != 0:
        return "FAIL", f"a push of {branch} to {remote} would fail; a person must run git push --dry-run and fix it"
    return "PASS", f"the specs repo has remote {remote} and a push of {branch} would work"


def check_default_branch(ctx):
    """Check 4: nothing in the settings lets the loop push to the default branch; GitHub's own rules are information."""
    text = ctx["pre"]
    default = plain(raw(text, "Default branch")) or "main"
    branch, merges = plain(raw(text, "Project branch")), plain(raw(text, "Item merges")).lower()
    if merges == "auto" and (branch == default or not branch.startswith("project/")):
        return "FAIL", (f"'Item merges: auto' aims at {branch or 'no project branch'}, not a project/ branch; a person "
                        "must set it to pr-only and approve again")
    if branch and not loop_paths.PROJECT_BRANCH.match(branch):
        return "FAIL", (f"the project branch '{branch}' is not one the loop accepts (item sessions refuse it as "
                        "--base); a person must write project/ then lowercase letters, digits and single hyphens, "
                        "and approve again")
    settings = read(ctx["settings"]) or ""
    found = re.search(r"^\s*-\s*Merge policy:\s*(.*)$", settings, re.MULTILINE)
    left = found and plain(found.group(1).split("<!--")[0]).lower() == "auto"
    ignored = f"; 'Merge policy: auto' in the settings is ignored: only a person merges into {default}" if left else ""
    enforced, why = ctx["rules"](loop_paths.project_key(ctx["root"]), default)
    seen = f"GitHub requires a status check on {default}" if enforced else f"GitHub rules not confirmed ({why})"
    return "PASS", f"no setting lets the loop push to {default}; for information: {seen}{ignored}"


def flow_scalar(text, at):
    """Return (a plain or quoted YAML scalar at text[at:], the index after it); raise Unreadable for anything else."""
    if text.startswith("'", at):
        end = at + 1
        while True:
            end = text.find("'", end)
            if end < 0:
                raise Unreadable("an unclosed quote")
            if not text.startswith("''", end):
                return text[at + 1:end].replace("''", "'"), end + 1
            end += 2
    if text.startswith('"', at):
        end = text.find('"', at + 1)
        if end < 0 or "\\" in text[at:end]:
            raise Unreadable("a double-quoted value with an escape, or unclosed")
        return text[at + 1:end], end + 1
    found = FLOW_PLAIN.match(text, at)
    if not found:
        raise Unreadable(f"no value at {text[at:at + 20]!r}")
    word = found.group().rstrip()
    return (None if word in ("null", "~") else word), at + len(word)


def flow_value(text, at=0):
    """Return (the YAML flow value at text[at:]: a {map}, a [list] or a scalar, the index after it).

    Only plain and simply quoted scalars are read; anything else (an anchor, a tag, a multi-line map, a repeated
    key) raises Unreadable, so a caller reports the workflow as indeterminate rather than guess.
    """
    at = len(text) - len(text[at:].lstrip())
    if text.startswith(("{", "["), at):
        close, found = ("}", {}) if text[at] == "{" else ("]", [])
        at += 1
        while True:
            at = len(text) - len(text[at:].lstrip())
            if text.startswith(close, at):
                return found, at + 1
            if isinstance(found, dict):
                key, at = flow_scalar(text, at)
                at = len(text) - len(text[at:].lstrip())
                value = None
                if text.startswith(":", at):
                    rest = text[at + 1:].lstrip()
                    at = len(text) - len(rest)
                    if not rest.startswith((",", close)):
                        value, at = flow_value(text, at)
                if not isinstance(key, str) or key in found:
                    raise Unreadable(f"a repeated or empty key {key!r}")
                found[key] = value
            else:
                value, at = flow_value(text, at)
                found.append(value)
            at = len(text) - len(text[at:].lstrip())
            if text.startswith(",", at):
                at += 1
            elif not text.startswith(close, at):
                raise Unreadable(f"an unclosed {'map' if close == '}' else 'list'}")
    if text.startswith(("&", "*", "!", "|", ">", "%", "@", "`"), at):
        raise Unreadable(f"a YAML feature the reader does not follow: {text[at:at + 20]!r}")
    return flow_scalar(text, at)


def whole_flow(text):
    """Return the flow value that is the whole of a text; raise Unreadable when anything follows it."""
    value, end = flow_value(text)
    if text[end:].strip():
        raise Unreadable(f"text after the value: {text[end:end + 20]!r}")
    return value


def flow_filters(value, event):
    """Return the filter lines (key: [a, b]) an inline `on:` value gives an event, None when it names no such event."""
    if isinstance(value, str):
        return [] if value == event else None
    if isinstance(value, list):
        if not all(isinstance(one, str) for one in value):
            raise Unreadable("an event list holding something other than names")
        return [] if event in value else None
    if not isinstance(value, dict):
        raise Unreadable("an `on:` value that is not a name, a list or a map")
    if event not in value:
        return None
    inner = value[event]
    if inner is None:
        return []
    if not isinstance(inner, dict):
        raise Unreadable(f"{event} given something other than a map of filters")
    lines = []
    for key, patterns in inner.items():
        patterns = [patterns] if isinstance(patterns, str) else patterns
        if not isinstance(patterns, list) or not all(isinstance(one, str) and "," not in one for one in patterns):
            raise Unreadable(f"{event}'s {key} is not a list of plain patterns")
        lines.append(f"{key}: [{', '.join(patterns)}]")
    return lines


def event_filters(text, event="pull_request"):
    """Return the filter lines a workflow gives an event (pull_request by default), or None when it has none.

    Raise Unreadable when the events are written inline in a shape the reader cannot interpret.
    """
    lines = [line.split(" #")[0].rstrip() for line in text.splitlines()]
    start = next((i for i, line in enumerate(lines) if re.match(r"""^["']?on["']?\s*:""", line)), None)
    if start is None:
        return None
    first = re.sub(r"""^["']?on["']?\s*:""", "", lines[start]).strip()
    if first:
        return flow_filters(whole_flow(first), event)
    block = []
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith((" ", "\t")):
            break
        block.append(line)
    mine = re.compile(rf"^\s*(?:-\s*)?{event}\s*(?::\s*(.*))?$")
    level = next((len(line) - len(line.lstrip()) for line in block if line.strip()), None)
    own = next((i for i, line in enumerate(block)  # an event key sits at the first level under on:, never deeper
                if len(line) - len(line.lstrip()) == level and mine.match(line)), None)
    if own is None:
        return None
    rest = (mine.match(block[own]).group(1) or "").strip()
    value = whole_flow(rest) if rest else None
    if isinstance(value, dict) or (rest and value is None):
        return flow_filters({event: value}, event)  # pull_request: {branches: [main]}, or null
    if rest and not isinstance(value, list):
        raise Unreadable(f"{event} given {rest!r}")
    indent = len(block[own]) - len(block[own].lstrip())
    inner = []
    for line in block[own + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        inner.append(line)
    return inner


def triggers_on_pull_request(text, branch):
    """Return True when a workflow's text runs on pull requests into the branch, False when not, per its filters."""
    inner = event_filters(text)
    return inner is not None and branch_allowed(inner, branch)


def types_problem(text):
    """Return why a workflow's pull_request(_target) types never run on a new or updated pull request, else None."""
    bad = None
    for event in ("pull_request", "pull_request_target"):
        try:
            inner = event_filters(text, event)
        except Unreadable:
            bad = "unreadable"
            continue
        types = None if inner is None else listed(inner, "types")
        if inner is None:
            continue
        if types is None or {"opened", "synchronize", "reopened"} & set(types):
            return None
        bad = "unreadable" if not types or any("$" in name for name in types) else (
            f"types {', '.join(types)} never run on a new or updated pull request")
    return bad


def listed(inner, key):
    """Return the patterns a workflow's filter key lists, inline or as a block, or None when the key is absent."""
    for i, line in enumerate(inner):
        found = re.match(rf"^\s*{key}\s*:\s*(.*)$", line)
        if not found:
            continue
        rest = found.group(1).strip()
        if rest:
            return [item.strip(" '\"") for item in rest.strip("[]").split(",") if item.strip(" '\"")]
        names = []
        for after in inner[i + 1:]:
            item = re.match(r"^\s*-\s*(.+?)\s*$", after)
            if not item:
                break
            names.append(item.group(1).strip("'\""))
        return names
    return None


def glob_matches(pattern, name):
    """Say whether a branch name matches a GitHub workflow glob (* stays inside a folder, ** crosses folders)."""
    body = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*").replace(r"\?", "[^/]")
    return re.fullmatch(body, name) is not None


def branch_allowed(inner, branch):
    """Say whether a pull_request block's branch filters let a pull request into the branch run the workflow."""
    only, ignored = listed(inner, "branches"), listed(inner, "branches-ignore")
    if only is not None:
        allowed = False
        for pattern in only:
            if pattern.startswith("!"):
                allowed = allowed and not glob_matches(pattern[1:], branch)
            elif glob_matches(pattern, branch):
                allowed = True
        return allowed
    return ignored is None or not any(glob_matches(pattern, branch) for pattern in ignored)


def has_path_filter(text):
    """Say whether a workflow filters on paths, so it may not run on every pull request."""
    return re.search(r"^\s*paths(?:-ignore)?\s*:|[{,]\s*paths(?:-ignore)?\s*:", text, re.MULTILINE) is not None


def check_ci(ctx):
    """Check 5: a CI workflow runs on pull requests into the default branch (the final pull request)."""
    default = plain(raw(ctx["pre"], "Default branch")) or "main"
    folder = os.path.join(ctx["root"], ".github", "workflows")
    ci = raw(ctx["pre"], "CI")
    names = [] if unnamed(ci) else [name.strip().lower() for name in plain(ci).split(",")]
    running, unreadable = [], []
    for file in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        text = read(os.path.join(folder, file)) or ""
        try:
            runs = file.endswith((".yml", ".yaml")) and triggers_on_pull_request(text, default)
        except Unreadable:
            unreadable.append(file)
            continue
        if runs:
            title = re.search(r"^name:\s*(.+?)\s*$", text, re.MULTILINE)
            running.append((file, (title.group(1).strip("'\"") if title else file).lower()))
    problems = {file: types_problem(read(os.path.join(folder, file)) or "") for file, _ in running}
    if running and all(problems.values()):
        file, why = next(iter(problems.items()))
        if why == "unreadable":
            return "FAIL", (f"CI readiness could not be established: the pull_request types in {file} cannot be "
                            "read reliably; a person must check that it runs when a pull request opens or updates")
        return "FAIL", (f"{file} {why}; a person must add opened, synchronize or reopened to its types, because the "
                        "final pull request needs a CI run")
    running = [(file, name) for file, name in running if not problems[file]]
    if unreadable and not any(not names or name in names or file.rsplit(".", 1)[0].lower() in names
                              for file, name in running):
        return "FAIL", (f"CI readiness could not be established: the events in {', '.join(unreadable)} are written "
                        "in a shape this check cannot read reliably; a person must check that it runs on pull "
                        f"requests into {default}")
    if not running:
        return "FAIL", (f"no workflow in .github/workflows runs on pull requests into {default}; a person must add "
                        "one, because the final pull request needs a CI run")
    if names and not any(name in names or file.rsplit(".", 1)[0].lower() in names for file, name in running):
        return "FAIL", (f"preflight.md names the CI {', '.join(names)}, but only {', '.join(f for f, _ in running)} "
                        f"runs on pull requests into {default}; correct one of them")
    filtered = [file for file, _ in running if has_path_filter(read(os.path.join(folder, file)) or "")]
    note = f"; for information: {', '.join(filtered)} has a paths filter, so it may not run on every pull request"
    return "PASS", f"{', '.join(file for file, _ in running)} runs on pull requests into {default}" + (
        note if filtered else "")


def check_commands(ctx):
    """Check 6: each command in preflight.md passes in a fresh clone of HEAD, run as the driver runs it."""
    commands, later = [], []
    for label in COMMANDS:
        value = raw(ctx["pre"], label) or ""
        found = [item.strip() for item in re.findall(r"`([^`]+)`", value)]
        if LATER in value.lower():
            later += found or [label]
        elif not unnamed(value) or found:
            commands += [item for item in found if item.lower() != "none"]
    waiting = f"; {len(later)} wait for the skeleton item" if later else ""
    unrunnable = []
    for command in commands + [item for item in later if item not in COMMANDS]:
        try:
            suite_clone.command_argv(command)
        except suite_clone.NoShell as error:
            unrunnable.append(str(error))
    if unrunnable:
        return "FAIL", "; ".join(unrunnable) + ("; a person must install bash (on Windows, Git for Windows) or "
                                                "correct preflight.md")
    if ctx.get("repo_only") and later:
        return "FAIL", (f"{', '.join(later)} wait for a skeleton item; before the backlog is written, the default "
                        "branch needs a test command that passes: draft the bootstrap (a CI workflow, the test "
                        "folders, one passing test) for a person to commit and push, and name its commands")
    if not commands:
        return "SKIP", "preflight.md names no command to run" + waiting
    code, head = suite_clone.git(ctx["root"], "rev-parse", "--verify", "HEAD")
    if code != 0:
        return "FAIL", f"the production clone has no commit to run the commands on ({head}); a person must check it"
    ctx.pop("after", None)
    if ctx.get("repo_only") and no_gh(ctx) and loop_paths.git(ctx["root"], "remote", "get-url", "origin") is None:
        ctx["after"] = ("SKIP", "origin compare: not run: " + no_origin(ctx["root"]) +
                        ", so HEAD was not compared with origin's default branch")
    elif ctx.get("repo_only"):
        default = plain(raw(ctx["pre"], "Default branch")) or "main"
        _, branches, why = remote_heads(ctx["root"], default)
        if branches.get(default) != head.strip():
            return "FAIL", (f"the commands run on the clone's HEAD {head.strip()[:12]}, which is not origin's {default}"
                            f" ({why or (branches.get(default) or 'no such branch')[:12]}); a person must push "
                            f"{default} (the bootstrap included) and check it out, then run this again")
    failed = []
    with tempfile.TemporaryDirectory() as where:
        try:
            tree = suite_clone.checkout(ctx["root"], where, head)
            suite_clone.cut(tree)
        except suite_clone.Failed as error:
            return "FAIL", f"{error}; a person must check the production clone"
        env = suite_clone.environment(tree=tree)
        for command in commands:
            try:
                code, why = run(suite_clone.command_argv(command, env), tree, ctx["timeout"], env=env)
            except suite_clone.NoShell as error:
                code, why = None, str(error)
            if code is None:
                failed.append(f"`{command}` could not run ({why})")
            elif code != 0:
                failed.append(f"`{command}` exited {code}")
    if failed:
        names = suite_clone.dropped()
        without = f" and without {', '.join(names)}" if names else ""
        return "FAIL", ("; ".join(failed) + f"; the commands ran as the driver runs them, in a fresh clone of "
                        f"{head[:12]} cut off from its origin{without}; a person must make each command pass there "
                        "(a test that needs a credential cannot be an approved command), or correct preflight.md")
    return "PASS", f"{len(commands)} command(s) ran and passed in a fresh clone of {head[:12]}" + waiting


def version_of(program, cwd):
    """Return a program's version as a tuple of numbers, or None when it prints none."""
    for flag in ("--version", "-V", "version"):
        code, out = run([program, flag], cwd, 30)
        found = VERSION.search(out) if code == 0 else None
        if found:
            return tuple(int(part) for part in found.group().split("."))
    return None


def check_programs(ctx):
    """Check 7: each outside program is present at its minimum version; entries are separated by semicolons."""
    value = raw(ctx["pre"], "Outside programs")
    if unnamed(value):
        return "SKIP", "preflight.md names no outside program"
    failed, count = [], 0
    for entry in (part.strip() for part in plain(value).split(";")):
        words = entry.split()
        if not words:
            continue
        count += 1
        name, wanted = words[0].strip("`"), VERSION.search(entry[len(words[0]):])
        if shutil.which(name) is None:
            failed.append(f"{name} is not installed")
        elif wanted:
            minimum = tuple(int(part) for part in wanted.group().split("."))
            found = version_of(name, ctx["root"])
            if found is None:
                failed.append(f"{name} prints no version to compare with {wanted.group()}")
            elif found < minimum:
                failed.append(f"{name} is {'.'.join(map(str, found))}, below {wanted.group()}")
    if failed:
        return "FAIL", "; ".join(failed) + "; a person must install or upgrade it, locally and in CI"
    return "PASS", f"{count} outside program(s) present at their minimum version"


def secret_names(ctx):
    """Return the names of the repository's CI secrets from gh, or an empty set when gh cannot say."""
    code, out = run([*ctx["gh"], "secret", "list", "--json", "name"], ctx["root"], 60)
    try:
        return {item["name"] for item in json.loads(out)} if code == 0 else set()
    except (ValueError, KeyError, TypeError):
        return set()


def check_keys(ctx):
    """Check 8: each key named is an environment variable or a CI secret; names only, a value is never printed."""
    value = raw(ctx["pre"], "Keys and accounts")
    if unnamed(value):
        return "SKIP", "preflight.md names no key or account"
    parts = [part.strip() for part in re.split(r"[,;]", plain(value)) if part.strip()]
    entries, skipped = [], 0
    for part in parts:
        found = NAME.match(part)
        if found:
            entries.append(found.group(1))
        elif WORDS.match(part):
            skipped += 1
        else:
            return "FAIL", ("an entry of 'Keys and accounts' is not a key name (capital letters, digits, "
                            "underscores); it may be a value, so it is not shown. A person must write names only, "
                            "and rotate any key pasted")
    note = f"; {skipped} entry(ies) not a key name, not checked" if skipped else ""
    if not entries:
        return "SKIP", "no key name to check" + note
    missing = [name for name in entries if not os.environ.get(name)]
    if missing:
        missing = [name for name in missing if name not in secret_names(ctx)]
    if missing:
        note += "; CI secrets not checked: no gh" if no_gh(ctx) else ""
        return "FAIL", (f"not set as an environment variable or a CI secret: {', '.join(missing)}; a person must set "
                        "each one (values are never shown here)" + note)
    return "PASS", f"{len(entries)} named key(s) present (names only)" + note


def allowed_names(text):
    """Return the dependency names under '## Allowed dependencies' in decisions.md."""
    lines = section(text, "Allowed dependencies")
    body = re.sub(r"<!--.*?-->", "", "\n".join(lines), flags=re.DOTALL)
    names = [item.strip(" `[]-*") for item in re.split(r"[,\n]", body)]
    return [name for name in names if name and name.lower() not in ("none", "names, or none")]


def check_guardrails(ctx):
    """Check 9: the guardrails are as stated, and each allowed dependency is on the allowlist where one is used."""
    text, root = ctx["pre"], ctx["root"]
    guards = plain(raw(text, "Guardrails")).lower()
    policies = [] if unnamed(raw(text, "Policies")) else [p.strip() for p in plain(raw(text, "Policies")).split(",")]
    problems, verified = [], []
    if guards.startswith("repo"):
        lock = read(os.path.join(root, "chock.lock"))
        try:
            packs = {pack["id"] for pack in json.loads(lock)["packs"]} if lock else None
        except (ValueError, KeyError, TypeError):
            packs = None
        if packs is None:
            problems.append("no readable chock.lock: a person must run guardrails/setup_guardrails.py")
        else:
            missing = [policy for policy in policies if policy not in packs]
            problems += [f"policies not in chock.lock: {', '.join(missing)}"] if missing else []
            verified.append(f"{len(policies)} policy id(s) in chock.lock")
    if plain(raw(text, "Dependency allowlist")).lower().startswith("in place"):
        allow = read(os.path.join(root, ".chock", "dependency-allowlist.txt"))
        decisions = read(os.path.join(ctx["folder"], "decisions.md")) or ""
        if allow is None:
            problems.append("no .chock/dependency-allowlist.txt: a person must create it")
        else:
            listed_names = {line.strip().lower() for line in allow.splitlines() if line.strip()
                            and not line.lstrip().startswith("#")}
            absent = [name for name in allowed_names(decisions) if name.lower() not in listed_names]
            problems += [f"allowed in decisions.md but not on the allowlist: {', '.join(absent)}"] if absent else []
            verified.append("allowlist covers decisions.md")
    if problems:
        return "FAIL", "; ".join(problems) + "; a person must fix it, then approve again if a project file changed"
    if not verified:
        return "SKIP", "nothing to check from the repo (agent-level or no guardrails, no allowlist)"
    return "PASS", "; ".join(verified)


def check_hooks(ctx):
    """Check 10: the loop's git hooks are installed in this clone."""
    if loop_gate.hooks_installed(ctx["root"]):
        return "PASS", "the loop's git hooks are installed in this clone"
    gate = os.path.join(HERE, "loop_gate.py")
    return "FAIL", f"the loop's git hooks are not installed here; a person must run: python3 {gate} git-hooks install"


def probe_clone(root, where):
    """Make a bare-bones clone of the production repo on a loop branch, with the same origin; return its path."""
    clone = os.path.join(where, "clone")
    loop_paths.trust_local(root)  # the repo under check: its local path is the driver's own
    done = loop_paths.run_in(where, ["clone", "-q", "--shared", "--no-checkout", root, clone], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=False, timeout=300)
    if done.returncode != 0:
        raise CouldNot("could not make a probe clone for the agent check")
    origin = loop_paths.git(root, "remote", "get-url", "origin")
    steps = ([["remote", "set-url", "origin", origin]] if origin else []) + [
        ["remote", "set-url", "--push", "origin", DUMMY_PUSH], ["symbolic-ref", "HEAD", f"refs/heads/{PROBE_BRANCH}"]]
    for step in steps:
        loop_paths.run_in(clone, step, capture_output=True, check=True, timeout=60)
    return clone


def missing_commands(allowed):
    """Return the git commands an item session needs and the allowed list lacks (the driver adds the plugin scripts)."""
    def covers(need):
        """Say whether an allowed prefix is the command or a longer form of it."""
        return any(entry == need or entry.startswith(need + " ") for entry in allowed)

    lacking = [" or ".join(need) for need in NEEDED if not any(covers(one) for one in need)]
    return lacking


def check_agent(ctx):
    """Check 11: the agent tool starts a non-interactive session, and the gate's hook decision appears in its output."""
    if os.environ.get(project_run.NO_PROBE):  # the driver's finish starts no session; it says why
        return "SKIP", os.environ[project_run.NO_PROBE]
    with tempfile.TemporaryDirectory() as where:
        return probe_agent(ctx, os.path.join(where, "settings.json"))


def probe_limits(ctx, found):
    """Return the probe's per-session limits: an item session's, its dollars capped by what is left of the project's.

    What is left is the project cap, or less when the driver says less is left (it can only narrow, never widen).
    """
    limits = dict(found["session_limits"])  # with --agent-command any limit, the project cap's too, is refused
    left = found.get("usd_cap")
    named = os.environ.get(project_run.PROBE_USD)
    if named is not None:
        try:
            value = float(named)
        except ValueError:
            value = math.nan
        if not math.isfinite(value) or value <= 0:
            raise project_run.Refused(f"the driver passed {project_run.PROBE_USD}={named!r}, not a positive amount")
        left = value if left is None else min(left, value)
    limits["usd"] = project_run.capped_usd(limits["usd"], left)
    return limits


def probe_agent(ctx, settings):
    """Run check 11's probe, with the session's allow rules written to the settings path."""
    text = ctx["pre"]
    named = plain(raw(text, "Agent tool")).split(" ")[0].lower()
    headless = project_run.read_json(project_run.HEADLESS) or {}
    agent = ctx["agent"] or (named if named in headless else "claude")
    try:
        allowed = project_run.allowed_commands(text)
        found = project_run.read_preflight(text)
        limits = probe_limits(ctx, found)
        top = shutil.which("git") and loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel")
        argv = project_run.session_argv(agent, PROBE, allowed, ctx["agent_command"], limits, add_dir=top or None,
                                        settings=settings, permissions=found["permissions"])
    except project_run.Refused as error:
        return "FAIL", f"{error}; a person must correct it, or name the command with --agent-command"
    lacking = missing_commands(allowed)
    if lacking:
        return "FAIL", (f"'Commands allowed without a prompt' lacks what an item session runs: {', '.join(lacking)}; "
                        "a person must add them and approve again")
    if not ctx["agent_command"] and os.path.basename(argv[0]) == "claude":
        argv = argv[:1] + list(MAX_TURNS) + argv[1:]
    if shutil.which(argv[0]) is None:
        return "SKIP", f"no agent tool on PATH ({argv[0]} was not found), so no session was started"
    with tempfile.TemporaryDirectory() as where:
        clone = probe_clone(ctx["root"], where)
        env = dict(os.environ)
        if top and not env.get(loop_paths.ENV_SPECS):
            env[loop_paths.ENV_SPECS] = top
        if os.environ.get(project_run.PROBE_OUT):  # the attempt is recorded before it runs: counted even if cut off
            project_run.write_atomic(os.environ[project_run.PROBE_OUT], "")
        code, out = run(argv, clone, ctx["timeout"], env)
        loop_paths.rmtree(clone, ignore_errors=True)
    if code is not None and os.environ.get(project_run.PROBE_OUT):  # what it reported, counted pass or fail
        project_run.write_atomic(os.environ[project_run.PROBE_OUT], out or "")
    if code is None:
        return "FAIL", f"{argv[0]} did not run a session ({out}); a person must check the agent tool starts headless"
    if REFUSED in out.lower():
        return "PASS", f"{argv[0]} ran a non-interactive session and the gate's hook refused the probe command"
    return "FAIL", (f"{argv[0]} ran a session (exit {code}) but the gate's refusal did not appear in its output; "
                    "a person must check that the plugin and its hook are installed in this agent")


def rules_sensitive(text):
    """Return the sensitive path patterns written under '## Sensitive paths' in rules.md."""
    body = re.sub(r"<!--.*?-->", "", "\n".join(section(text, "Sensitive paths")), flags=re.DOTALL)
    if body.strip().strip("[]").strip().lower() in ("", "none", "globs, or none"):
        return set()
    names = [re.sub(r"^[-*]\s+", "", item.strip()).strip(" `[]") for item in re.split(r"[,\n]", body)]
    return {name for name in names if name and name.lower() != "none"}


def check_sensitive(ctx):
    """Check 12: the sensitive paths in the settings file equal those in rules.md."""
    rules = read(os.path.join(ctx["folder"], "rules.md"))
    if rules is None or not os.path.isfile(ctx["settings"]):
        return "FAIL", f"rules.md or the settings file is missing; a person must approve: {approve_hint()}"
    want, have = rules_sensitive(rules), set(select_checks.sensitive_paths(None, ctx["settings"]))
    if want != have:
        diff = sorted(want ^ have)
        return "FAIL", (f"the settings file and rules.md differ on sensitive paths ({', '.join(diff)}); a person must "
                        "edit the Sensitive paths line in the settings file to match rules.md")
    return "PASS", f"{len(want)} sensitive path pattern(s) match in the settings file and rules.md"


def check_budget(ctx):
    """Check 13: the budget and stop lines are in the settings file, as the approved preflight.md states them."""
    where = ctx.get("run_settings") or ctx["settings"]  # a split keeps its own budget and stop lines
    text = read(where)
    if text is None:
        return "FAIL", f"the settings file {where} is missing; a person must approve: {approve_hint()}"
    lines, problems = check_backlog.settings_lines(ctx["pre"])
    if problems:
        return "FAIL", "; ".join(problems)
    wanted = dict(lines)
    problems = [f"'{label}' is missing from preflight.md" for label in ("Project budget", "Time limit per item")
                if label not in wanted]
    for label, value in lines:
        found = re.search(rf"^-\s*{re.escape(label)}:\s*(.*)$", text, re.MULTILINE)
        have = found.group(1).split("<!--")[0].strip() if found else None
        if have is None:
            problems.append(f"'{label}' is not in the settings file")
        elif have != value:
            problems.append(f"'{label}' differs between the settings file and preflight.md")
    if problems:
        return "FAIL", "; ".join(problems) + f"; a person must approve again: {approve_hint()}"
    return "PASS", f"{len(lines)} settings line(s) match preflight.md, budget and stop lines included"


CHECKS = (
    (1, "approval", check_approval), (2, "repo", check_repo), (3, "specs repo", check_specs),
    (4, "default branch", check_default_branch), (5, "CI", check_ci), (6, "commands", check_commands),
    (7, "programs", check_programs), (8, "keys", check_keys), (9, "guardrails", check_guardrails),
    (10, "git hooks", check_hooks), (11, "agent", check_agent), (12, "sensitive paths", check_sensitive),
    (13, "budget", check_budget),
)


REPO_CHECKS = (2, 3, 5, 6)


def build_context(args, words):
    """Return what the checks read: the clone, the project folder and its files; raise CouldNot if they are missing."""
    try:
        root = loop_paths.production_root(args.repo)
    except (OSError, subprocess.SubprocessError) as error:
        raise CouldNot(f"git could not run: {error}") from error
    if root is None:
        raise CouldNot(f"{os.path.abspath(args.repo)} is not inside a git repository; run this in the production repo")
    if words:
        path = words[0]
    else:
        try:
            paths = loop_paths.resolve(root, args.specs)
        except loop_paths.NotSet as error:
            raise CouldNot(str(error)) from error
        path = split_folder(paths) if paths.get("layout") == 2 else os.path.join(paths["folder"], "project")
    split = os.path.isfile(os.path.join(path, loop_paths.SPLIT_FILE))
    folder = os.path.abspath(path if split else check_backlog.folder_of(path))
    pre = read(os.path.join(folder, "preflight.md"))
    if pre is None:
        raise CouldNot(f"cannot read {os.path.join(folder, 'preflight.md')}")
    return {"root": root, "folder": folder, "pre": pre, "gh": split_command(args.gh), "agent": args.agent,
            "agent_command": args.agent_command, "timeout": args.timeout, "rules": requires_checks,
            "settings": os.path.join(os.path.dirname(folder), check_backlog.SETTINGS),
            "run_settings": os.path.join(folder, check_backlog.SETTINGS) if split else None}


def split_folder(paths):
    """Return the one project split of a layout-2 project folder; raise CouldNot when there is none or several."""
    try:
        found = [name for name, folder in loop_paths.split_dirs(paths).items()
                 if loop_paths.split_kind(folder) == "project"]
    except loop_paths.NotSet as error:
        raise CouldNot(str(error)) from error
    if len(found) == 1:
        return loop_paths.split_dirs(paths)[found[0]]
    raise CouldNot(f"{paths['folder']} holds {len(found)} project splits ({', '.join(found) or 'none'}); name the "
                   "one to check: preflight.py check <split folder>")


def run_checks(ctx, out=sys.stdout):
    """Run every check (only the repository checks, before any approval, when ctx has repo_only), print one line
    each, and return the statuses in order."""
    found = []
    for number, name, function in CHECKS:
        if ctx.get("repo_only") and number not in REPO_CHECKS:
            continue
        if not ctx.get("repo_only") and number in GATED and found and found[0] != "PASS":
            status, message = "FAIL", NOT_RUN
            print(f"{status} {number:>2} {name}: {message}", file=out)
            found.append(status)
            continue
        try:
            status, message = function(ctx)
        except (OSError, subprocess.SubprocessError) as error:
            status, message = "FAIL", f"could not run ({type(error).__name__}); a person must run this check by hand"
        print(f"{status} {number:>2} {name}: {message}", file=out)
        found.append(status)
        extra = ctx.pop("after", None)
        if extra:
            print(f"{extra[0]} {number:>2} {name}: {extra[1]}", file=out)
            found.append(extra[0])
    return found


def main(argv=None):
    """Run the checks; exit 0 when every one passes or skips, 1 when any fails, 2 when they could not run."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("words", nargs="*", help="[check | repo] [project folder]; found from the repo if omitted. "
                                                 "repo runs only the repository checks (2, 3, 5, 6), which need no "
                                                 "approval or backlog: intake runs it before it writes the backlog")
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--specs", help="use this specs repo instead of the saved one")
    parser.add_argument("--gh", default="gh", help="the gh command line")
    parser.add_argument("--agent", help="the agent tool whose headless command is probed (default: from preflight.md)")
    parser.add_argument("--agent-command", help="probe with this command line; __PROMPT__, __ALLOWED__ and __MODE__ "
                                                "stand in (strict needs __MODE__)")
    parser.add_argument("--timeout", type=int, default=project_run.COMMAND_SECONDS,
                        help="seconds a command or the probe session may take")
    args = parser.parse_args(argv)
    mode = args.words[0] if args.words[:1] in (["check"], ["repo"]) else "check"
    words = args.words[1:] if args.words[:1] in (["check"], ["repo"]) else args.words
    if len(words) > 1:
        parser.error("at most one project folder")
    if mode == "repo" and (gate_unread.item_session() or os.environ.get("ENGINEERING_LOOP_ALLOWED")):
        print("error: preflight.py repo runs the commands preflight.md names with no approval, so it runs only at "
              "intake, in the person's own session, never in an item session", file=sys.stderr)
        return 2
    try:
        ctx = build_context(args, words)
        ctx["repo_only"] = mode == "repo"
        found = run_checks(ctx)
    except CouldNot as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"preflight: {found.count('PASS')} PASS, {found.count('FAIL')} FAIL, {found.count('SKIP')} SKIP")
    return 1 if "FAIL" in found else 0


if __name__ == "__main__":
    sys.exit(main())
