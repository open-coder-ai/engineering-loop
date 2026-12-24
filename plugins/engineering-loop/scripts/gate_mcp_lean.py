"""A lean run's pull request opened or edited through a code host's MCP tool: the rules of gh pr create and edit.

The call reaches the hook only where its matcher names these tools; the matcher does not yet.
"""
import gate_judge_lean as judge
import gate_pr_text
from gate_base import CannotCheck, head_branch
from gate_gitrepo import known
from gate_rules import check

OPENS = ("create_pull_request", "create_merge_request")
EDITS = ("update_pull_request", "update_merge_request")
NUMBERS = ("pullNumber", "pull_number", "pullRequestNumber", "merge_request_iid", "mergeRequestIid", "iid")
TEXTS = ("body", "description")
NAMING = ("owner", "repo", "project_id", "id", "title", *TEXTS, *NUMBERS)  # all an edit of the text holds


def opened(repo, given):
    """Return the findings for a call that opens a pull request."""
    head = str(given.get("head") or given.get("source_branch") or "").rpartition(":")[2] or head_branch(repo)
    run = judge.run_of(repo, head)
    if not run:
        return []
    base = given.get("base") or given.get("target_branch")
    title, body = str(given.get("title") or ""), str(next((given[key] for key in TEXTS if given.get(key)), ""))
    found = check(repo, "pr", target=base, head=f"refs/heads/{head}", branch=head, agent=True)
    found += gate_pr_text.findings(["--title", title, "--body", body], repo, "")
    return found + judge.text_findings(repo, run, head, [title], [body])


def edited(repo, given):
    """Return the findings for a call that edits one: only the title and the text, as gh pr edit."""
    number = next((str(given[key]) for key in NUMBERS if str(given.get(key) or "").isdigit()), None)
    run, branch = judge.target(repo, number)
    if not run:
        return []
    other = sorted(key for key, value in given.items() if key not in NAMING and value not in (None, ""))
    if other:
        return [f"lean: an agent changes only the title and the text of a pull request, not {', '.join(other)}"]
    title = [str(given["title"])] if given.get("title") else []
    bodies = [str(given[key]) for key in TEXTS if given.get(key) is not None]
    text = ["--title", " ".join(title), "--body", " ".join(bodies)]
    return gate_pr_text.findings(text, repo, "") + judge.text_findings(repo, run, branch, title, bodies)


def refusal(tool, given, repo):
    """Return the refusal for an MCP call that opens or edits a lean run's pull request, else ""."""
    name = str(tool).rpartition("__")[2]
    if not str(tool).startswith("mcp__") or name not in OPENS + EDITS or not known(repo):
        return ""
    try:
        found = judge.asked(lambda: (opened if name in OPENS else edited)(repo, given))
    except CannotCheck as error:
        found = [f"the gate could not check this call: {error}"]
    return "Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in found) if found else ""
