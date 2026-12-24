"""A lean run's pull request opened or edited through a code host's MCP tool: the rules of gh pr create and edit.

The call reaches the hook only where its matcher names these tools.
"""
import re
import urllib.parse

import gate_ghwrites
import gate_judge_lean as judge
import gate_pr_text
import lean_record
from gate_base import CannotCheck, git, head_branch
from gate_ghwrites import pr_refusal
from gate_gitrepo import known
from gate_rules import check
from gate_rules_lean_carried import rule_lean_carried
from loop_paths_records import origin_key

OPENS = ("create_pull_request", "create_merge_request")
EDITS = ("update_pull_request", "update_merge_request")
NUMBERS = ("pullNumber", "pull_number", "pullRequestNumber", "merge_request_iid", "mergeRequestIid", "iid")
TEXTS = ("body", "description")
HEADS = ("head", "source_branch")
STATES = ("state", "state_event", "draft")  # gh pr close, reopen and ready are no agent's either
HOSTED = re.compile(r"^(?:(?:https?|ssh|git)://|[\w.-]+@[\w.-]+:)")  # an origin a code host holds


def one_of(given, keys):
    """Return the first of the keys the call gives, else None."""
    return next((given[key] for key in keys if given.get(key) is not None), None)


def remotes(repo):
    """Return host/path of every remote of this repository that a code host holds, origin or not."""
    held = git(repo, "config", "--get-regexp", r"^remote\..*\.url$", check=False) or ""
    urls = [line.partition(" ")[2].strip() for line in held.splitlines()]
    return [key for key in (origin_key(url) for url in urls if HOSTED.match(url)) if key]


def elsewhere(repo, tool, given):
    """Say whether the call is for another repository: it names none of the remotes, nothing else says it is about a
    lean run here, and the two can be told apart."""
    owner, name, project = (str(given.get(key) or "") for key in ("owner", "repo", "project_id"))
    named = f"{owner}/{name}" if owner and name else urllib.parse.unquote(project)
    ours = remotes(repo)
    if "/" not in named or not ours:
        return False
    wanted = "/" + named.strip("/").removesuffix(".git").lower()
    if any(f"/{key}".endswith(wanted) for key in ours):
        return False
    if tool in OPENS:  # a fork's pull request into another repository, or a renamed one: its head is a run's here
        whose, _, branch = str(one_of(given, HEADS) or "").rpartition(":")
        owners = {part for key in ours for part in key.split("/")[1:-1]}
        return not (branch and (not whose or whose.lower() in owners) and judge.run_of(repo, branch))
    number = str(one_of(given, NUMBERS))
    found = judge.numbered(repo, number if number.isdigit() else None)  # the run's own record may name the repository
    recorded = str(lean_record.get(found[0], "pr")).lower() if found else ""
    return not any(f"{wanted}{part}{number}" in recorded for part in ("/pull/", "/-/merge_requests/"))


def branch_of(given):
    """Return the head branch the call names, or ""."""
    return str(one_of(given, HEADS) or "").rpartition(":")[2]


def opened(repo, given):
    """Return the findings for a call that opens a pull request."""
    head = branch_of(given) or head_branch(repo)
    run = judge.run_of(repo, head)
    if not run:  # another branch: judged only for the lean runs' commits it holds
        local = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{head}", check=False)
        ref = f"refs/heads/{head}" if local else f"refs/remotes/origin/{head}"
        return rule_lean_carried(repo, "pr", ref, head, True)
    base = one_of(given, ("base", "target_branch"))
    title, body = str(given.get("title") or ""), one_of(given, TEXTS)
    body = body if isinstance(body, str) else None  # no text: it holds no block
    found = check(repo, "pr", target=base, head=f"refs/heads/{head}", branch=head, agent=True)
    found += gate_pr_text.findings(["--title", title, "--body", body or ""], repo, "")
    return found + judge.said_findings(repo, run, head, [title], [body])


def edited(repo, given):
    """Return the findings for a call that edits one, as gh pr edit gets them: a new text holds the end block."""
    number = one_of(given, NUMBERS)
    number = str(number) if str(number).isdigit() else None
    run, branch = judge.target(repo, number, branch_of(given) or None)
    if not run:
        return []
    ref, found = f"refs/heads/{branch}", []
    base = one_of(given, ("base", "target_branch"))
    if base is not None:
        found += pr_refusal("edit", ["--base", str(base)])
        found += check(repo, "base", target=str(base), branch=branch, agent=True)
    states = [key for key in STATES if given.get(key) is not None]
    if states:
        found.append(f"lean: an agent does not change a pull request's {', '.join(states)}")
    title = [str(given["title"])] if given.get("title") else []
    bodies = [body if isinstance(body, str) else None for body in [one_of(given, TEXTS)] if body is not None]
    if bodies:
        found += check(repo, "pr", head=ref, branch=branch, agent=True)
    text = ["--title", " ".join(title), "--body", " ".join(body or "" for body in bodies)]
    found += gate_pr_text.findings(text, repo, "")
    if bodies or title and lean_record.get(run, "facts"):
        found += judge.said_findings(repo, run, branch, title, bodies)
    return found


def refusals(tool, given, repo):
    """Return the hook's refusal of an MCP call: a write no agent makes, else a lean run's pull request rules."""
    return gate_ghwrites.mcp_refusal(tool, given) or refusal(tool, given, repo)


def refusal(tool, given, repo):
    """Return the refusal for an MCP call that opens or edits a lean run's pull request, else ""."""
    name = str(tool).rpartition("__")[2]
    if not str(tool).startswith("mcp__") or name not in OPENS + EDITS or not known(repo):
        return ""
    try:
        if judge.asked(lambda: elsewhere(repo, name, given)):
            return ""
        found = judge.asked(lambda: (opened if name in OPENS else edited)(repo, given))
    except CannotCheck as error:
        found = [f"the gate could not check this call: {error}"]
    return "Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in dict.fromkeys(found)) if found else ""
