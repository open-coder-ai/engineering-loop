"""Say whether this run may merge its own pull request (auto) or must stop at an open one (pr-only), and why."""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import loop_gate
import loop_paths

BRANCH = re.compile(r"^loop/(\d+)-")
POLICY = re.compile(r"^\s*-\s*Merge policy:\s*(.*)$", re.MULTILINE)
ITEM_POLICY = re.compile(r"^\s*-\s*Item merges:\s*(.*)$", re.MULTILINE)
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


def asked_for(settings_text, pattern=POLICY):
    """Return the merge policy a settings line states: 'auto' only when the line says exactly that."""
    found = pattern.search(settings_text)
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
    """Return (checks, strict, admins) from classic protection, checks as (name, app id or None); None if malformed."""
    if not isinstance(answer, dict):
        return None
    protection = answer.get("protection")
    if protection is None:
        return [], False, False
    if not isinstance(protection, dict):
        return None
    required = protection.get("required_status_checks")
    if required is None:
        return [], False, False
    if not isinstance(required, dict):
        return None
    listed = [required.get(name) for name in ("contexts", "checks")]
    if any(value is not None and not isinstance(value, list) for value in listed):
        return None
    if required.get("enforcement_level", "off") == "off":
        return [], False, False
    checks = {(str(name), None) for name in listed[0] or []}
    for item in listed[1] or []:
        if not isinstance(item, dict) or not isinstance(item.get("context"), str):
            return None
        app = item.get("app_id")
        checks.add((item["context"], app if isinstance(app, int) and app > 0 else None))
    admins = protection.get("enforce_admins")
    return sorted(checks, key=str), required.get("strict") is True, isinstance(admins, dict) and admins.get(
        "enabled") is True


def required_by_rules(answer):
    """Return (requirements, queues): (ruleset id, checks, strict) per required-checks rule, ids with a queue rule."""
    if not isinstance(answer, list) or not all(isinstance(rule, dict) for rule in answer):
        return None
    found, queues = [], set()
    for rule in answer:
        ident = rule.get("ruleset_id")
        ident = ident if isinstance(ident, int) and ident > 0 else None
        if rule.get("type") == "merge_queue":
            queues.add(ident)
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
        found.append((ident, checks, (parameters or {}).get("strict_required_status_checks_policy") is True))
    return found, queues


def ruleset_flaw(gh, base, ident):
    """Return why a ruleset can be skipped (not active, bypass actors, unreadable), or None when it cannot."""
    if ident is None:
        return "a ruleset's id was not reported, so it could not be read"
    answer = gh_json(gh, f"{base}/rulesets/{ident}")
    if not isinstance(answer, dict):
        return f"ruleset {ident} could not be read"
    if answer.get("enforcement") != "active":
        return f"ruleset {ident} is not active"
    bypass = answer.get("bypass_actors")
    if not isinstance(bypass, list) or bypass:
        return f"ruleset {ident} has bypass actors or does not report them, so the check can be skipped"
    return None


def sources_of(name, by_branch, by_rules):
    """Return every place that requires the check: ('classic', app, strict, admins) or ('rules', app, ok, id)."""
    found = []
    for check, app in by_branch[0]:
        if check == name:
            found.append(("classic", app, by_branch[1], by_branch[2]))
    for ident, checks, strict in by_rules[0]:
        for check, app in checks:
            if check == name:
                found.append(("rules", app, strict or ident in by_rules[1], ident))
    return found


def judge_name(gh, base, branch, name, app, by_branch, by_rules):
    """Return None when one named check is required up to date by an unbypassable rule, else the reason."""
    found = sources_of(name, by_branch, by_rules)
    if not found:
        return "missing"
    found = [source for source in found if str(source[1]) == app]
    if not found:
        return f"the required verification check does not come from the app {app} named in the settings"
    why = []
    for kind, _, fresh, extra in found:
        if not fresh:
            why.append(f"{branch} requires no up-to-date rule or merge queue, so the check may miss the candidate")
        elif kind == "classic" and not extra:
            why.append("branch protection does not apply to administrators, who could merge past the check")
        elif kind == "rules" and ruleset_flaw(gh, base, extra):
            why.append(ruleset_flaw(gh, base, extra))
        else:
            return None
    return why[0]


def github_enforces(key, branch, names, app):
    """Return (True, None) when GitHub requires every named check, from the named app, on an up-to-date candidate."""
    repo = GITHUB.match(key)
    if repo and not all(PART.fullmatch(part) and set(part) != {"."} for part in repo.groups()):
        return False, "the origin remote's owner or name is not usable, so GitHub could not be asked"
    if not repo:
        return False, "the origin remote is not a github.com repository, so GitHub cannot be asked"
    gh = shutil.which("gh")
    if gh is None:
        return False, "the gh command is not installed, so GitHub could not be asked"
    base = "repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repo.groups())
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    real = gh_json(gh, base)
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{quoted}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{quoted}"))
    if not isinstance(real, dict) or not isinstance(real.get("default_branch"), str):
        return False, "GitHub could not be asked for the repository's default branch"
    if real["default_branch"] != branch:
        return False, f"the settings name {branch} as the default branch; the repository's is {real['default_branch']}"
    if by_branch is None or by_rules is None:
        return False, "GitHub could not be asked about the default branch's required checks"
    outcomes = {name: judge_name(gh, base, branch, name, app, by_branch, by_rules) for name in sorted(names)}
    if all(why == "missing" for why in outcomes.values()):
        return False, f"GitHub does not require any of the named verification checks on {branch}"
    for name, why in outcomes.items():
        if why:
            return False, (f"GitHub does not require the named verification check {name} on {branch}; every one "
                           "must be required" if why == "missing" else why)
    return True, None


def requires_checks(key, branch):
    """Return (True, None) when GitHub requires at least one status check on a branch, else (False, the reason)."""
    repo = GITHUB.match(key)
    if not repo or not all(PART.fullmatch(part) and set(part) != {"."} for part in repo.groups()):
        return False, "the origin remote is not a github.com repository GitHub can be asked about"
    gh = shutil.which("gh")
    if gh is None:
        return False, "the gh command is not installed, so GitHub could not be asked"
    base = "repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repo.groups())
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{quoted}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{quoted}"))
    if by_branch is None or by_rules is None:
        return False, f"GitHub could not be asked about the required checks on {branch}"
    if by_branch[0] or any(checks for _, checks, _ in by_rules[0]):
        return True, None
    return False, f"GitHub requires no status check on {branch}"


def approved_preflight(paths):
    """Return (preflight.md text, None) when approval.json lists the committed preflight.md, else (None, the reason)."""
    folder, path = paths["folder"], os.path.join(paths["folder"], "project", "preflight.md")
    approval = loop_gate.committed_file(folder, "project/approval.json")
    if approval is None:
        return None, f"the project has no approval.json committed in the specs repo ({folder}/project)"
    try:
        listed = json.loads(approval)["files"].get("preflight.md")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "approval.json cannot be read as an approval"
    if not isinstance(listed, str):
        return None, "approval.json does not list preflight.md"
    committed = loop_gate.committed_file(folder, "project/preflight.md")
    if committed is None:
        return None, "preflight.md is not committed in the specs repo"
    if loop_gate.working_file(path) != committed:
        return None, "preflight.md has uncommitted changes"
    if hashlib.sha256(committed).hexdigest() != listed:
        return None, "preflight.md is not the one approval.json lists (it changed after the approval)"
    return committed.decode("utf-8", "replace"), None


def decide_item(repo, paths, item, found):
    """Return ('auto', None) or ('pr-only', reason) for an item's pull request into its project branch."""
    if found:
        return "pr-only", found[0]
    text, why = approved_preflight(paths)
    if text is None:
        return "pr-only", why
    if asked_for(text, ITEM_POLICY) != "auto":
        return "pr-only", "the approved preflight.md does not say 'Item merges: auto'"
    if not on_loop_branch(repo):
        return "pr-only", "the production repo is not on a loop branch"
    if not loop_gate.hooks_installed(repo):
        return "pr-only", "the loop's git hooks are not installed in this clone (loop_gate.py git-hooks install)"
    if not hook_recorded(paths["production"]):
        return "pr-only", "the loop's gate has recorded no hook call for this repo in the last 12 hours"
    enforced, why = requires_checks(paths["key"], item["base"])
    return ("auto", None) if enforced else ("pr-only", why)


def item_of(repo, paths):
    """Return (item.json of the run the repo is on, its findings); (None, []) for a single run."""
    found = BRANCH.match(loop_paths.git(repo, "symbolic-ref", "--quiet", "--short", "HEAD") or "")
    if not found:
        return None, []
    folder = loop_paths.spec_dir(paths, found.group(1))
    try:
        history = loop_gate.check_tests_locked.history_of(folder) if folder else None
    except loop_gate.check_tests_locked.HistoryUnreadable as error:
        raise loop_paths.NotSet(str(error)) from error
    try:
        return loop_gate.item_of(folder, paths, history)
    except loop_gate.CannotCheck as error:
        raise loop_paths.NotSet(str(error)) from error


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
    try:
        item, found = item_of(repo, paths)
    except loop_paths.NotSet as error:
        return "pr-only", f"item.json is not usable: {error}"
    if item:
        return decide_item(repo, paths, item, found)
    if found:
        return "pr-only", found[0]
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
    if not app:
        return "pr-only", "no verification app is named in the settings; name the app that produces the check"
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
