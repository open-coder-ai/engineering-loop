"""Say whether this run may merge its own pull request (auto) or must stop at an open one (pr-only), and why."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

import loop_paths

BRANCH = re.compile(r"^loop/(\d+)-")
POLICY = re.compile(r"^\s*-\s*Merge policy:\s*(.*)$", re.MULTILINE)
DEFAULT_BRANCH = re.compile(r"^\s*-\s*Default branch:\s*\[?\s*([\w./-]+)", re.MULTILINE)
GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
MARKER = os.path.join(".run", "gate-hook.json")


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


def spec_folder(repo, paths):
    """Return the spec folder of the loop branch the production repo is on, or None."""
    branch = loop_paths.git(repo, "symbolic-ref", "--quiet", "--short", "HEAD") or ""
    number = BRANCH.match(branch)
    return loop_paths.spec_dir(paths, number.group(1)) if number else None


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


def protected_by_branch(answer):
    """Say whether classic branch protection requires at least one status check."""
    checks = ((answer.get("protection") or {}).get("required_status_checks") or {}) if isinstance(answer, dict) else {}
    return checks.get("enforcement_level", "off") != "off" and bool(checks.get("contexts") or checks.get("checks"))


def protected_by_rules(answer):
    """Say whether a ruleset active on the branch requires at least one status check."""
    rules = answer if isinstance(answer, list) else []
    return any(
        isinstance(rule, dict)
        and rule.get("type") == "required_status_checks"
        and (rule.get("parameters") or {}).get("required_status_checks")
        for rule in rules
    )


def github_enforces(key, branch):
    """Return (True, None) when GitHub requires status checks on the branch, else (False, why not)."""
    repo = GITHUB.match(key)
    if not repo:
        return False, "the origin remote is not a github.com repository, so GitHub cannot be asked"
    gh = shutil.which("gh")
    if gh is None:
        return False, "the gh command is not installed, so GitHub could not be asked"
    base = f"repos/{repo.group(1)}/{repo.group(2)}"
    by_branch = gh_json(gh, f"{base}/branches/{branch}")
    if by_branch is not None and protected_by_branch(by_branch):
        return True, None
    by_rules = gh_json(gh, f"{base}/rules/branches/{branch}")
    if by_rules is not None and protected_by_rules(by_rules):
        return True, None
    if by_branch is None or by_rules is None:
        return False, "GitHub could not be asked about the default branch's required checks"
    return False, f"GitHub requires no status checks on {branch}"


def decide(repo, settings, pr_only):
    """Return ('auto', None) or ('pr-only', reason) for the production repo."""
    if pr_only:
        return "pr-only", "asked for with --pr-only"
    try:
        paths = loop_paths.resolve(repo)
    except loop_paths.NotSet as error:
        if settings is None:
            return "pr-only", f"no settings file: {error}"
        paths = None
    text = read(settings or paths["settings"])
    if text is None:
        return "pr-only", f"the settings file {settings or paths['settings']} is missing"
    if asked_for(text) != "auto":
        return "pr-only", "the settings file does not say 'Merge policy: auto'"
    folder = spec_folder(repo, paths) if paths else None
    if folder is None or not os.path.exists(os.path.join(folder, MARKER)):
        return "pr-only", "the loop's gate has not been seen running as a hook in this session"
    branch = DEFAULT_BRANCH.search(text)
    if not branch:
        return "pr-only", "the settings file names no default branch"
    enforced, why = github_enforces(paths["key"], branch.group(1))
    return ("auto", None) if enforced else ("pr-only", why)


def main(argv=None):
    """Print the merge policy for this run; exit 0 with a decision, 2 outside a repository."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
    parser.add_argument("--pr-only", action="store_true", help="stop at an open pull request whatever the settings say")
    args = parser.parse_args(argv)
    if loop_paths.production_root(args.repo) is None:
        print(f"error: {os.path.abspath(args.repo)} is not inside a git repository", file=sys.stderr)
        return 2
    policy, reason = decide(args.repo, args.settings, args.pr_only)
    print(f"merge policy: {policy}" + (f" ({reason})" if reason else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
