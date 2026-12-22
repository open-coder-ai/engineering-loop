"""Preflight's reading of the rules GitHub says a branch enforces: required checks, protection, rulesets."""
import json
import os
import re
import subprocess
import urllib.parse

import interpreter
import loop_paths
from preflight_base import no_gh


GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
PART = re.compile(r"[A-Za-z0-9_.-]+")


def gh_json(gh, path):
    """Return the parsed answer of `gh api <path>`, or None when GitHub could not be asked."""
    argv = [*gh, "api", path] if isinstance(gh, list) else [gh, "api", path]
    try:
        result = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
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


def github_base(key):
    """Return (the `repos/<owner>/<name>` API path, None) for a github.com project key, else (None, the reason)."""
    repo = GITHUB.match(key)
    if not repo and os.path.isabs(key):  # project_key returns the repo's path when it has no origin
        return None, "no remote: the repo has no usable origin, so GitHub was not asked"
    if not repo or not all(PART.fullmatch(part) and set(part) != {"."} for part in repo.groups()):
        return None, "the origin remote is not a github.com repository GitHub can be asked about"
    return "repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repo.groups()), None


def requires_checks(key, branch):
    """Return (True, None) when GitHub requires at least one status check on a branch, else (False, the reason)."""
    base, why = github_base(key)
    if base is None:
        return False, why
    gh = interpreter.present("gh")
    if gh is None:
        return False, "no gh: the gh command is not on PATH, so GitHub was not asked"
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{quoted}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{quoted}"))
    if by_branch is None or by_rules is None:
        return False, f"GitHub could not be asked about the required checks on {branch}"
    if by_branch or any(by_rules):
        return True, None
    return False, f"GitHub requires no status check on {branch}"


def protection_flags(answer):
    """Return {rule: present?} that classic protection states, or None when the answer is not a protection object."""
    if not isinstance(answer, dict) or "url" not in answer:
        return None
    flags = {}
    for rule, key in (("deletion", "allow_deletions"), ("non-fast-forward", "allow_force_pushes")):
        value = answer.get(key)
        enabled = value.get("enabled") if isinstance(value, dict) else None
        if isinstance(enabled, bool):
            flags[rule] = not enabled
    flags["pull request"] = isinstance(answer.get("required_pull_request_reviews"), dict)
    return flags


def protection_checks(answer):
    """Return the (name, app id or None) checks classic protection requires, or None when it cannot be read."""
    if protection_flags(answer) is None:
        return None
    required = answer.get("required_status_checks")
    if required is None:
        return []
    if not isinstance(required, dict):
        return None
    found = {}
    for item in required.get("checks") or []:
        if not isinstance(item, dict) or not isinstance(item.get("context"), str):
            return None
        app = item.get("app_id")
        found[item["context"]] = app if isinstance(app, int) and app > 0 else None
    for name in required.get("contexts") or []:
        found.setdefault(str(name), None)
    return sorted(found.items(), key=str)


def ruleset_types(answer):
    """Return the set of rule types the rulesets apply to a branch, or None when the answer is not a rule list."""
    if not isinstance(answer, list) or not all(isinstance(rule, dict) for rule in answer):
        return None
    return {rule.get("type") for rule in answer}


def rule_line(branch, label, sources):
    """Return one `rule` line from [(source name, True/False/None)]: present, absent, or unmeasured."""
    seen = [name for name, state in sources if state]
    if seen:
        return f"rule {branch} {label}: present ({' and '.join(seen)})"
    if all(state is False for _, state in sources):
        return f"rule {branch} {label}: absent (read from {' and '.join(name for name, _ in sources)})"
    unread = " and ".join(name for name, state in sources if state is None)
    return f"rule {branch} {label}: unmeasured ({unread} answer not read)"


def check_lines(branch, ruleset, classic):
    """Return the required-checks line from the ruleset and classic lists (None: not read), with each app id."""
    found = {}
    for source, listed in (("ruleset", ruleset), ("classic", classic)):
        for name, app in listed or []:
            found.setdefault((name, app), []).append(source)
    if found:
        text = "; ".join(f"{name} ({'integration_id ' + str(app) if app else 'no integration_id'}; {' and '.join(src)})"
                         for (name, app), src in sorted(found.items(), key=str))
        return f"rule {branch} required status checks: present: {text}"
    states = [("ruleset", None if ruleset is None else False), ("classic", None if classic is None else False)]
    return rule_line(branch, "required status checks", states)


def effective_rules(ctx, branch):
    """Return report-only lines on what GitHub says the default branch enforces (rulesets and classic protection)
    and never a verdict: each rule is present, absent, or unmeasured when GitHub could not be read."""
    labels = ("deletion blocked", "non-fast-forward blocked", "pull request required", "required status checks")
    base, why = github_base(loop_paths.project_key(ctx["root"]))
    if base is None or no_gh(ctx):
        why = why or "no gh: the gh command is not on PATH, so GitHub was not asked"
        return [f"rule {branch} {label}: unmeasured ({why})" for label in labels]
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    rules = gh_json(ctx["gh"], f"{base}/rules/branches/{quoted}")
    protection = gh_json(ctx["gh"], f"{base}/branches/{quoted}/protection")
    types, flags = ruleset_types(rules), protection_flags(protection)
    lines = []
    for label, rule_type, flag in (("deletion blocked", "deletion", "deletion"),
                                   ("non-fast-forward blocked", "non_fast_forward", "non-fast-forward"),
                                   ("pull request required", "pull_request", "pull request")):
        lines.append(rule_line(branch, label, [("ruleset", None if types is None else rule_type in types),
                                               ("classic", None if flags is None else flags.get(flag))]))
    by_rules = required_by_rules(rules)
    listed = None if by_rules is None else [item for checks in by_rules for item in checks]
    lines.append(check_lines(branch, listed, protection_checks(protection)))
    return lines
