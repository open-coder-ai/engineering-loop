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
PART = re.compile(r"[A-Za-z0-9_.-]+")
SAFE_BRANCH = re.compile(r"[A-Za-z0-9._/-]+")
GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
NEEDED = "engineering-loop/all-pass"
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


def named(entries):
    """Return the check names in a list of required checks, each a name or an object with a 'context'."""
    found = {item.get("context") if isinstance(item, dict) else item for item in entries}
    return {name for name in found if isinstance(name, str)}


def branch_contexts(answer):
    """Return the status checks classic branch protection requires; None when the answer is not the shape expected."""
    if not isinstance(answer, dict):
        return None
    protection = answer.get("protection")
    if protection is None:
        return set()
    if not isinstance(protection, dict):
        return None
    checks = protection.get("required_status_checks")
    if checks is None:
        return set()
    if not isinstance(checks, dict):
        return None
    listed = [checks.get(name) for name in ("contexts", "checks")]
    if any(value is not None and not isinstance(value, list) for value in listed):
        return None
    if checks.get("enforcement_level", "off") == "off":
        return set()
    return {name for value in listed for name in named(value or [])}


def rule_contexts(answer):
    """Return the status checks rulesets on the branch require; None when the answer is not the shape expected."""
    if not isinstance(answer, list) or not all(isinstance(rule, dict) for rule in answer):
        return None
    found = set()
    for rule in answer:
        if rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            return None
        required = (parameters or {}).get("required_status_checks")
        if required is not None and not isinstance(required, list):
            return None
        found |= named(required or [])
    return found


def github_enforces(key, branch):
    """Return (True, None) when GitHub requires the loop's all-pass status on the branch, else (False, why not)."""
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
    by_branch = branch_contexts(gh_json(gh, f"{base}/branches/{branch}"))
    if NEEDED in (by_branch or ()):
        return True, None
    by_rules = rule_contexts(gh_json(gh, f"{base}/rules/branches/{branch}"))
    if NEEDED in (by_rules or ()):
        return True, None
    if by_branch is None or by_rules is None:
        return False, "GitHub could not be asked about the default branch's required checks"
    if not by_branch | by_rules:
        return False, f"GitHub requires no status checks on {branch}, so {NEEDED} is not required"
    return False, f"the required status checks on {branch} do not include {NEEDED}"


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
    enforced, why = github_enforces(paths["key"], branch.group(1))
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
