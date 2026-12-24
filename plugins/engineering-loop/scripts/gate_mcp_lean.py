"""A lean run's pull request opened or edited through a code host's MCP tool: the rules of gh pr create and edit.

The call reaches the hook only where its matcher names these tools.
"""
import re
import urllib.parse

import gate_judge_lean as judge
import gate_pr_text
import lean_record
from gate_base import CannotCheck, git, head_branch
from gate_ghwrites import pr_refusal
from gate_gitrepo import known
from gate_rules import check
from loop_paths_records import origin_key

OPENS = ("create_pull_request", "create_merge_request")
EDITS = ("update_pull_request", "update_merge_request")
NUMBERS = ("pullNumber", "pull_number", "pullRequestNumber", "merge_request_iid", "mergeRequestIid", "iid")
TEXTS = ("body", "description")
STATES = ("state", "state_event", "draft")  # gh pr close, reopen and ready are no agent's either
HOSTED = re.compile(r"^(?:(?:https?|ssh|git)://|[\w.-]+@[\w.-]+:)")  # an origin a code host holds


def one_of(given, keys):
    """Return the first of the keys the call gives, else None."""
    return next((given[key] for key in keys if given.get(key) is not None), None)


def elsewhere(repo, given):
    """Say whether the call names another repository than this one's origin; False where the two cannot be told."""
    url = (git(repo, "config", "--get", "remote.origin.url", check=False) or "").strip()
    if not HOSTED.match(url):
        return False
    owner, name, project = (str(given.get(key) or "") for key in ("owner", "repo", "project_id"))
    named = f"{owner}/{name}" if owner and name else urllib.parse.unquote(project)
    ours = origin_key(url)
    if "/" not in named or not ours:
        return False
    return not f"/{ours}".endswith("/" + named.strip("/").removesuffix(".git").lower())


def branch_of(given):
    """Return the head branch the call names, or ""."""
    return str(one_of(given, ("head", "source_branch")) or "").rpartition(":")[2]


def opened(repo, given):
    """Return the findings for a call that opens a pull request."""
    head = branch_of(given) or head_branch(repo)
    run = judge.run_of(repo, head)
    if not run:
        return []
    base = one_of(given, ("base", "target_branch"))
    title, body = str(given.get("title") or ""), one_of(given, TEXTS)
    body = body if isinstance(body, str) else None  # no text: it holds no block
    found = check(repo, "pr", target=base, head=f"refs/heads/{head}", branch=head, agent=True)
    found += gate_pr_text.findings(["--title", title, "--body", body or ""], repo, "")
    return found + judge.text_findings(repo, run, head, [title], [body])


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
        found += judge.text_findings(repo, run, branch, title, bodies)
    return found


def refusal(tool, given, repo):
    """Return the refusal for an MCP call that opens or edits a lean run's pull request, else ""."""
    name = str(tool).rpartition("__")[2]
    if not str(tool).startswith("mcp__") or name not in OPENS + EDITS or not known(repo) or elsewhere(repo, given):
        return ""
    try:
        found = judge.asked(lambda: (opened if name in OPENS else edited)(repo, given))
    except CannotCheck as error:
        found = [f"the gate could not check this call: {error}"]
    return "Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in dict.fromkeys(found)) if found else ""
