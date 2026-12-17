"""Preflight's reading of the latest CI run on a branch: passed, failed, blocked or unknown, never a guess."""
import shutil
import urllib.parse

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


def counts(gh, base, run, workflows, required):
    """Say whether a run is one preflight judges: a workflow preflight.md names, or one with a required job."""
    if run.get("name") in workflows:
        return True
    if not required:
        return False
    jobs = gh_json(gh, f"{base}/actions/runs/{run.get('id')}/jobs")
    listed = jobs.get("jobs") if isinstance(jobs, dict) else None
    return isinstance(listed, list) and any(isinstance(job, dict) and job.get("name") in required for job in listed)


def latest_run(key, branch, workflows=()):
    """Return (state, detail) for the CI that counts on a branch: success, failure, blocked, none or unknown.

    Only the newest run of each workflow that preflight.md names (`workflows`) or that has a job GitHub requires on
    the branch counts: an unrelated failed nightly, docs or link-check workflow never fails a correct project. With
    neither named nor required there is nothing to judge, which is unknown, not a pass.
    blocked is a failed run none of whose jobs started a step (the usual cause is a billing or spending-limit block).
    none is a branch with no run that counts; unknown is anything GitHub could not be asked or a run still going.
    """
    base, why = github_base(key)
    if base is None:
        return "unknown", why
    gh = shutil.which("gh")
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
    newest, seen = [], set()
    for run in runs:  # newest first: keep the first run of each workflow that counts
        if isinstance(run, dict) and run.get("name") not in seen:
            seen.add(run.get("name"))
            if counts(gh, base, run, workflows, required):
                newest.append(run)
    if not newest:
        return "none", f"no CI run that counts found on {branch}"
    states = [judge(gh, base, run, branch) for run in newest]
    for wanted in ("failure", "blocked", "unknown"):
        found = [one for one in states if one[0] == wanted]
        if found:
            return found[0]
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
