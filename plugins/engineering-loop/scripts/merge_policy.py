"""Say whether this run may merge its own pull request (auto) or must stop at an open one (pr-only), and why."""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import loop_paths

BRANCH = re.compile(r"^loop/(\d+)-")
POLICY = re.compile(r"^\s*-\s*Merge policy:\s*(.*)$", re.MULTILINE)
DEFAULT_BRANCH = re.compile(r"^\s*-\s*Default branch:\s*\[?\s*([\w./-]+)", re.MULTILINE)
CHECKS = re.compile(r"^\s*-\s*Verification check:\s*(.*)$", re.MULTILINE)
APP = re.compile(r"^\s*-\s*Verification app:\s*(.*)$", re.MULTILINE)
PART = re.compile(r"[A-Za-z0-9_.-]+")
SAFE_BRANCH = re.compile(r"[A-Za-z0-9._/-]+")
GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
MARKER = "hook-seen.json"
FRESH = datetime.timedelta(hours=12)


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def asked_for(settings_text):
    """Return the merge policy the settings file states: 'auto' only when the line says exactly that."""
    found = POLICY.search(settings_text)
    value = found.group(1).split("<!--")[0].strip().strip("[]` ").lower() if found else ""
    return "auto" if value == "auto" else "pr-only"


def on_loop_branch(repo):
    """Say whether the production repo is on a loop/[nnn]-... branch."""
    return bool(BRANCH.match(loop_paths.git(repo, "symbolic-ref", "--quiet", "--short", "HEAD") or ""))


def hook_recorded(root):
    """Say whether the gate's hook recorded a call for this production repo in the last 12 hours.

    The file is in the person's own folder and an agent with file access can write it: it tells a host with no
    hook from one with a hook, and proves nothing against an agent that forges it.
    """
    try:
        saved = json.loads(read(os.path.join(loop_paths.home(), MARKER)) or "")
        seen = datetime.datetime.fromisoformat(str(saved["repos"][root]["seen"]).replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError):
        return False
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=datetime.timezone.utc)
    age = datetime.datetime.now(datetime.timezone.utc) - seen
    return datetime.timedelta(0) <= age <= FRESH


def gh_json(gh, path):
    """Return the parsed answer of `gh api <path>`, or None when GitHub could not be asked."""
    try:
        result = subprocess.run([gh, "api", path], capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def required_by_branch(answer):
    """Return (checks, strict) from classic branch protection, checks as (name, app id or None); None when malformed."""
    if not isinstance(answer, dict):
        return None
    protection = answer.get("protection")
    if protection is None:
        return [], False
    if not isinstance(protection, dict):
        return None
    required = protection.get("required_status_checks")
    if required is None:
        return [], False
    if not isinstance(required, dict):
        return None
    listed = [required.get(name) for name in ("contexts", "checks")]
    if any(value is not None and not isinstance(value, list) for value in listed):
        return None
    if required.get("enforcement_level", "off") == "off":
        return [], False
    checks = {(str(name), None) for name in listed[0] or []}
    for item in listed[1] or []:
        if not isinstance(item, dict) or not isinstance(item.get("context"), str):
            return None
        app = item.get("app_id")
        checks.add((item["context"], app if isinstance(app, int) and app > 0 else None))
    return sorted(checks, key=str), required.get("strict") is True


def required_by_rules(answer):
    """Return (checks, strict, merge queue) from rulesets on the branch, as above; None when malformed."""
    if not isinstance(answer, list) or not all(isinstance(rule, dict) for rule in answer):
        return None
    checks, strict, queue = [], False, False
    for rule in answer:
        queue = queue or rule.get("type") == "merge_queue"
        if rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            return None
        required = (parameters or {}).get("required_status_checks")
        if required is not None and not isinstance(required, list):
            return None
        for item in required or []:
            if not isinstance(item, dict) or not isinstance(item.get("context"), str):
                return None
            app = item.get("integration_id")
            checks.append((item["context"], app if isinstance(app, int) and app > 0 else None))
        strict = strict or (parameters or {}).get("strict_required_status_checks_policy") is True
    return checks, strict, queue


def github_enforces(key, branch, names, app):
    """Return (True, None) when GitHub requires a named, trusted check on an up-to-date or queued candidate."""
    repo = GITHUB.match(key)
    if repo and not all(PART.fullmatch(part) and set(part) != {"."} for part in repo.groups()):
        return False, "the origin remote's owner or name is not usable, so GitHub could not be asked"
    if not repo:
        return False, "the origin remote is not a github.com repository, so GitHub cannot be asked"
    gh = shutil.which("gh")
    if gh is None:
        return False, "the gh command is not installed, so GitHub could not be asked"
    base = "repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repo.groups())
    branch = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{branch}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{branch}"))
    if by_branch is None or by_rules is None:
        return False, "GitHub could not be asked about the default branch's required checks"
    found = [(name, seen) for name, seen in by_branch[0] + by_rules[0] if name in names]
    if not found:
        return False, f"GitHub does not require any of the named verification checks on {branch}"
    if app:
        found = [(name, seen) for name, seen in found if str(seen) == app]
        if not found:
            return False, f"the required verification check does not come from the app {app} named in the settings"
    elif not any(seen is not None for _, seen in found):
        return False, "GitHub reports no app for the required verification check and the settings name none"
    if not (by_branch[1] or by_rules[1] or by_rules[2]):
        return False, f"{branch} requires no up-to-date rule or merge queue, so the check may miss the candidate"
    return True, None


def named_checks(text):
    """Return (names, app) from the settings' 'Verification check' and 'Verification app' lines."""
    def value(pattern):
        found = pattern.search(text)
        return found.group(1).split("<!--")[0].strip().strip("[]` ") if found else ""
    names = {name.strip() for name in value(CHECKS).split(",")} - {"", "none"}
    return names, value(APP) if value(APP).isdigit() else ""


def usable(branch):
    """Say whether a branch name is safe to put in an API path: no '..', no leading '-' or '/', no '//'."""
    return bool(SAFE_BRANCH.fullmatch(branch)) and ".." not in branch and "//" not in branch and not (
        branch.startswith(("-", "/")) or "." in branch.split("/"))


def decide(repo, pr_only):
    """Return ('auto', None) or ('pr-only', reason) for the production repo."""
    if pr_only:
        return "pr-only", "asked for with --pr-only"
    try:
        paths = loop_paths.resolve(repo)
    except loop_paths.NotSet as error:
        return "pr-only", f"no settings file: {error}"
    text = read(paths["settings"])
    if text is None:
        return "pr-only", f"the settings file {paths['settings']} is missing"
    if asked_for(text) != "auto":
        return "pr-only", "the settings file does not say 'Merge policy: auto'"
    if not on_loop_branch(repo):
        return "pr-only", "the production repo is not on a loop branch"
    if not hook_recorded(paths["production"]):
        return "pr-only", "the loop's gate has recorded no hook call for this repo in the last 12 hours"
    branch = DEFAULT_BRANCH.search(text)
    if not branch:
        return "pr-only", "the settings file names no default branch"
    if not usable(branch.group(1)):
        return "pr-only", "the default branch name in the settings file is not usable"
    names, app = named_checks(text)
    if not names:
        return "pr-only", ("no verification check is named in the settings; the loop's own GitHub check is parked, "
                           "so the run stops at the pull request")
    enforced, why = github_enforces(paths["key"], branch.group(1), names, app)
    return ("auto", None) if enforced else ("pr-only", why)


def main(argv=None):
    """Print the merge policy for this run; exit 0 with a decision, 2 outside a repository."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--pr-only", action="store_true", help="stop at an open pull request whatever the settings say")
    args = parser.parse_args(argv)
    if loop_paths.production_root(args.repo) is None:
        print(f"error: {os.path.abspath(args.repo)} is not inside a git repository", file=sys.stderr)
        return 2
    policy, reason = decide(args.repo, args.pr_only)
    print(f"merge policy: {policy}" + (f" ({reason})" if reason else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
