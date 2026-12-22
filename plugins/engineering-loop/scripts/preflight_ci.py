"""Preflight's reading of the latest CI run on a branch: passed, failed, blocked or unknown, never a guess."""
import urllib.parse

import interpreter

from preflight_rules import gh_json, github_base, required_by_branch, required_by_rules

FAILED = ("failure", "cancelled", "timed_out", "startup_failure", "action_required", "stale")


def required_names(gh, base, branch):
    """Return the names of the checks GitHub requires on a branch (classic protection and rulesets), or None."""
    quoted = "/".join(urllib.parse.quote(part, safe="") for part in branch.split("/"))
    by_branch = required_by_branch(gh_json(gh, f"{base}/branches/{quoted}"))
    by_rules = required_by_rules(gh_json(gh, f"{base}/rules/branches/{quoted}"))
    if by_branch is None or by_rules is None:
        return None
    return {name for name, _ in by_branch} | {name for rule in by_rules for name, _ in rule}


def named_by(run, workflows):
    """Return the entry of `workflows` that names a run, by its workflow name or file (any case), or None."""
    path = str(run.get("path") or "").split("@")[0].lower()
    base = path.rsplit("/", 1)[-1]
    ways = {str(run.get("name") or "").lower(), path, base, base.rsplit(".", 1)[0]} - {""}
    return next((one for one in workflows if one.lower() in ways), None)


def counts(gh, base, run, workflows, required):
    """Say whether a run is one preflight judges: a workflow preflight.md names, or one with a required job."""
    if named_by(run, workflows):
        return True
    if not required:
        return False
    jobs = gh_json(gh, f"{base}/actions/runs/{run.get('id')}/jobs")
    listed = jobs.get("jobs") if isinstance(jobs, dict) else None
    return isinstance(listed, list) and any(isinstance(job, dict) and job.get("name") in required for job in listed)


def latest_run(key, branch, workflows=()):
    """Return (state, detail) for the CI that counts on a branch: success, failure, blocked, none or unknown.

    Only the newest run of each workflow that preflight.md names (`workflows`, by name or file, any case) or that has
    a job GitHub requires on the branch counts: an unrelated failed nightly, docs or link-check workflow never fails
    a correct project. A named workflow or required check that no run matches (external CI) is unknown, never a pass.
    blocked is a failed run none of whose jobs started a step (the usual cause is a billing or spending-limit block).
    none is a branch with no run at all; unknown is anything GitHub could not be asked or a run still going.
    """
    base, why = github_base(key)
    if base is None:
        return "unknown", why
    gh = interpreter.present("gh")
    if gh is None:
        return "unknown", "no gh: the gh command is not on PATH, so GitHub was not asked about CI runs"
    required = required_names(gh, base, branch)
    if required is None:
        return "unknown", f"GitHub could not be asked about the required checks on {branch}"
    if not workflows and not required:
        return "unknown", f"no CI workflow is named in preflight.md and GitHub requires no check on {branch}"
    quoted = urllib.parse.quote(branch, safe="")
    answer = gh_json(gh, f"{base}/actions/runs?branch={quoted}&per_page=100")
    runs = answer.get("workflow_runs") if isinstance(answer, dict) else None
    if not isinstance(runs, list):
        return "unknown", f"GitHub could not be asked about CI runs on {branch}"
    if not runs:
        return "none", f"no CI run found on {branch}"
    newest, seen = [], set()
    for run in (one for one in runs if isinstance(one, dict)):  # newest first: the first run of each workflow file
        which = run.get("path") or run.get("name")  # two files may share one name
        if which not in seen:
            seen.add(which)
            if counts(gh, base, run, workflows, required):
                newest.append(run)
    states = [judge(gh, base, run, branch) for run in newest]
    for wanted in ("failure", "blocked", "unknown"):
        found = [one for one in states if one[0] == wanted]
        if found:
            return found[0]
    missing = [one for one in workflows if not any(named_by(run, [one]) for run in newest)]
    if missing or not newest:
        if missing:
            return "unknown", f"no workflow named {', '.join(missing)} ran on {branch}"
        return "unknown", f"no run with a required check ({', '.join(sorted(required))}) found on {branch}"
    return states[0]


def judge(gh, base, run, branch):
    """Return (state, detail) for one run."""
    name, sha = run.get("name") or "CI", str(run.get("head_sha") or "")[:12]
    if run.get("status") != "completed":
        return "unknown", f"the latest run of {name} on {branch} ({sha}) is still {run.get('status')}"
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return "success", f"{name} passed on {branch} ({sha})"
    if conclusion not in FAILED:
        return "unknown", f"the latest run of {name} on {branch} ({sha}) ended {conclusion}"
    jobs = gh_json(gh, f"{base}/actions/runs/{run.get('id')}/jobs")
    listed = jobs.get("jobs") if isinstance(jobs, dict) else None
    if isinstance(listed, list) and listed and not any(isinstance(job, dict) and job.get("steps") for job in listed):
        return "blocked", (f"{name} did not run on {branch} ({sha}): no job started, usually a billing or "
                           "spending-limit block")
    return "failure", f"{name} {conclusion} on {branch} ({sha})"
