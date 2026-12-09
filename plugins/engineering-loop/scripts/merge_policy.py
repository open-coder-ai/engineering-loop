"""Say whether an item may merge into its project branch (auto) or stop at a pull request; never auto into main."""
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
from loop_md import console_replace

BRANCH = loop_gate.BRANCH  # loop/[feature], legacy loop/[nnn]-[slug], and any other name under loop/
ITEM_POLICY = re.compile(r"^\s*-\s*Item merges:\s*(.*)$", re.MULTILINE)
PART = re.compile(r"[A-Za-z0-9_.-]+")
GITHUB = re.compile(r"^github\.com/([^/]+)/([^/]+)$")
MARKER = "hook-seen.json"
FRESH = datetime.timedelta(hours=12)
DEFAULT_REASON = "only a person merges into the default branch"


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def asked_for(text):
    """Return the item merge policy a preflight.md line states: 'auto' only when the line says exactly that."""
    found = ITEM_POLICY.search(text)
    value = found.group(1).split("<!--")[0].strip().strip("[]` ").lower() if found else ""
    return "auto" if value == "auto" else "pr-only"


def on_loop_branch(repo):
    """Say whether the production repo is on a loop/[feature] or legacy loop/[nnn]-[slug] branch."""
    return bool(BRANCH.match(loop_gate.head_branch(repo)))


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


def as_text(data):
    """Return a file's bytes with CRLF read as LF, as the approval hashes it, so a Windows checkout compares equal."""
    return None if data is None else data.replace(b"\r\n", b"\n")


def approved_preflight(paths, split="project"):
    """Return (preflight.md text, None) when approval.json lists the committed preflight.md, else (None, the reason).

    The documents sit in project/ in layout 1 and in the split's folder in layout 2.
    """
    folder, path = paths["folder"], os.path.join(paths["folder"], split, "preflight.md")
    approval = loop_gate.committed_file(folder, f"{split}/approval.json")
    if approval is None:
        return None, f"the project has no approval.json committed in the specs repo ({folder}/{split})"
    try:
        listed = json.loads(approval)["files"].get("preflight.md")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "approval.json cannot be read as an approval"
    if not isinstance(listed, str):
        return None, "approval.json does not list preflight.md"
    committed = as_text(loop_gate.committed_file(folder, f"{split}/preflight.md"))
    if committed is None:
        return None, "preflight.md is not committed in the specs repo"
    if as_text(loop_gate.working_file(path)) != committed:
        return None, "preflight.md has uncommitted changes"
    if hashlib.sha256(committed).hexdigest() != listed:
        return None, "preflight.md is not the one approval.json lists (it changed after the approval)"
    return committed.decode("utf-8", "replace"), None


def decide_item(repo, paths, item, found):
    """Return ('auto', None) or ('pr-only', reason) for an item's pull request into its project branch."""
    if found:
        return "pr-only", found[0]
    try:
        split = item["base"].split("/", 1)[1] if loop_paths.layout_of(paths["folder"]) == 2 else "project"
    except loop_paths.NotSet as error:
        return "pr-only", str(error)
    text, why = approved_preflight(paths, split)
    if text is None:
        return "pr-only", why
    if asked_for(text) != "auto":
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
    found = BRANCH.match(loop_gate.head_branch(repo))
    if not found:
        return None, []
    try:
        folder = loop_gate.spec_folder(paths, found.group(1))
    except loop_gate.CannotCheck as error:
        raise loop_paths.NotSet(str(error)) from error
    try:
        history = loop_gate.check_tests_locked.history_of(folder) if folder else None
    except loop_gate.check_tests_locked.HistoryUnreadable as error:
        raise loop_paths.NotSet(str(error)) from error
    try:
        return loop_gate.item_of(folder, paths, history)
    except loop_gate.CannotCheck as error:
        raise loop_paths.NotSet(str(error)) from error


def decide(repo, pr_only):
    """Return ('auto', None) only for an item into its project branch; the default branch is always 'pr-only'."""
    try:
        paths = loop_paths.resolve(repo)
    except loop_paths.NotSet:
        return "pr-only", DEFAULT_REASON
    if read(paths["settings"]) is None:
        return "pr-only", DEFAULT_REASON
    try:
        item, found = item_of(repo, paths)
    except loop_paths.NotSet as error:
        return "pr-only", f"item.json is not usable: {error}"
    if not item:
        return "pr-only", DEFAULT_REASON
    if pr_only:
        return "pr-only", "asked for with --pr-only"
    return decide_item(repo, paths, item, found)


def main(argv=None):
    """Print the merge policy for this run; exit 0 with a decision, 2 outside a repository."""
    console_replace()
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
