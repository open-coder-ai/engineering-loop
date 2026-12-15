"""Preflight's reading of the latest CI run on a branch: passed, failed, blocked or unknown, never a guess."""
import shutil
import urllib.parse

from preflight_rules import gh_json, github_base

FAILED = ("failure", "cancelled", "timed_out", "startup_failure", "action_required", "stale")


def latest_run(key, branch):
    """Return (state, detail) for the newest CI run on a branch: state is success, failure, blocked, none or unknown.

    blocked is a failed run none of whose jobs started a step (the usual cause is a billing or spending-limit block).
    none is a branch with no run at all; unknown is anything GitHub could not be asked or a run still going.
    """
    base, why = github_base(key)
    if base is None:
        return "unknown", why
    gh = shutil.which("gh")
    if gh is None:
        return "unknown", "no gh: the gh command is not on PATH, so GitHub was not asked about CI runs"
    quoted = urllib.parse.quote(branch, safe="")
    answer = gh_json(gh, f"{base}/actions/runs?branch={quoted}&per_page=1")
    runs = answer.get("workflow_runs") if isinstance(answer, dict) else None
    if not isinstance(runs, list):
        return "unknown", f"GitHub could not be asked about CI runs on {branch}"
    if not runs or not isinstance(runs[0], dict):
        return "none", f"no CI run found on {branch}"
    run = runs[0]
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
