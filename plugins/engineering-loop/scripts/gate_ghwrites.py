"""The gh writes no agent makes: a review, a comment, a close or reopen, a ready, lock or branch update of a pull
request, an issue write, a pull request edit past title and body."""
import re

from gate_base import GH_VALUE_FLAGS
from gate_ghwords import api_method, api_path
from gate_shell import subcommand

PERSON = "Only a person does that: say it in your report and the person posts it."

PR_REFUSED = {
    "review": "A gh pr review in any form (comment, request-changes, approve) is refused: no agent reviews a pull "
              "request. " + PERSON,
    "comment": "A gh pr comment is refused: no agent comments on a pull request this way. " + PERSON,
    "close": "A gh pr close is refused: no agent closes a pull request. A person closes it; say why in your report.",
    "reopen": "A gh pr reopen is refused: no agent reopens a pull request. A person reopens it; say why in your "
              "report.",
    "ready": "A gh pr ready is refused: no agent marks a pull request ready for review or back to a draft. A person "
             "does that once CI is green; say in your report that the pull request is ready for it.",
    "lock": "A gh pr lock is refused: no agent locks a pull request's conversation. A person does that; say why in "
            "your report.",
    "unlock": "A gh pr unlock is refused: no agent unlocks a pull request's conversation. A person does that; say "
              "why in your report.",
    "update-branch": "A gh pr update-branch is refused: no agent updates a pull request's branch on the remote. "
                     "Bring main in with a merge commit in your own checkout and push the branch, or say in your "
                     "report that it is behind and a person updates it.",
}
ISSUE_REFUSED = {
    "comment": "A gh issue comment is refused: no agent comments on an issue. " + PERSON,
}
ISSUE_OTHER = ("A gh issue {kind} is refused: no agent opens, edits, closes, reopens, locks, pins or moves an issue. "
               "A person does that; put what is needed in your report. Reading (gh issue list, gh issue view) is fine.")
ISSUE_WRITES = ("close", "reopen", "edit", "delete", "lock", "unlock", "transfer", "pin", "unpin", "create")
EDIT_OTHER = ("A gh pr edit with an option other than --title, --body or --body-file is refused: no agent changes a "
              "pull request's base, reviewers, labels or state. A person does that; to update the report on the pull "
              "request, edit its title or body.")
API_WRITE = ("A gh api {method} to {what} is refused: no agent writes pull requests, issues, comments, labels, "
             "milestones, reviews, merges or git refs through the API. A person does that; say what is needed in "
             "your report. Reading (GET) is fine.")
GRAPHQL_WRITE = ("A gh api graphql {name} is refused: no agent comments on, closes, reopens, readies, locks, labels "
                 "or edits a pull request or an issue through GraphQL. A person does that; say what is needed in "
                 "your report.")

EDIT_ALLOWED = {"--title": True, "-t": True, "--body": True, "-b": True, "--body-file": True, "-F": True,
                "--repo": True, "-R": True}
WRITES = ("POST", "PUT", "PATCH", "DELETE")
# The endpoints an api write is refused on. Opening a pull request (POST pulls) and a merge (PUT pulls/N/merge) have
# their own rules in gate_judge_gh_rules, so they are left to those.
WRITE_PATH = re.compile(r"^repos/[^/\s]+/[^/\s]+/(pulls|issues|git/refs|merges|comments|labels|milestones)(?:[/?]|$)")
EDIT_PULL = re.compile(r"^repos/[^/\s]+/[^/\s]+/pulls/\d+/?$")  # the pull request itself: no query, no sub-path
EDIT_FIELDS = ("title", "body")  # the only fields a gh api PATCH of a pull request may set, as gh pr edit's two
OPEN_PULL = re.compile(r"^repos/[^/\s]+/[^/\s]+/pulls/?(?:\?\S*)?$")
MERGE_PULL = re.compile(r"^repos/[^/\s]+/[^/\s]+/pulls/[^/\s]+/merge\b")
GRAPHQL_MUTATION = re.compile(r"\b(addComment|closePullRequest|reopenPullRequest|closeIssue|reopenIssue|"
                              r"updateIssueComment|deleteIssueComment|addPullRequestReviewComment|"
                              r"addPullRequestReviewThreadReply|minimizeComment|deleteIssue|transferIssue|"
                              r"markPullRequestReadyForReview|updatePullRequestBranch|lockLockable|unlockLockable|"
                              r"createIssue|updateIssue|pinIssue|unpinIssue|createLabel|updateLabel|deleteLabel|"
                              r"addLabelsToLabelable|removeLabelsFromLabelable|createMilestone|updateMilestone|"
                              r"deleteMilestone)\b")


def pr_refusal(kind, args):
    """Return the refusal for a gh pr subcommand an agent never runs, else []: args are the words after the kind."""
    if kind in PR_REFUSED:
        return [PR_REFUSED[kind]]
    if kind == "edit" and not edit_only_text(args):
        return [EDIT_OTHER]
    return []


def issue_refusal(kind):
    """Return the refusal for a gh issue subcommand an agent never runs, else []."""
    if kind in ISSUE_REFUSED:
        return [ISSUE_REFUSED[kind]]
    return [ISSUE_OTHER.format(kind=kind)] if kind in ISSUE_WRITES else []


def edit_only_text(args):
    """Say whether gh pr edit sets nothing but the title or body: every option is one of those (or -R), any other
    option, a bundle or a flag the gate does not know is not. A value that starts with - is the option's value."""
    skip, ended = False, False
    for token in args:
        if skip:
            skip = False
        elif ended or not token.startswith("-") or token == "-":
            continue
        elif token == "--":
            ended = True
        elif token in EDIT_ALLOWED:
            skip = True
        elif token.startswith("--") and token.partition("=")[0] in EDIT_ALLOWED:
            continue
        elif re.match(r"^-[tbFR].", token) and not token.startswith("--"):
            continue  # -tTitle, -bBody, -Ffile, -Rowner/repo: the value is attached
        else:
            return False
    return True


def field_keys(after):
    """Return the keys of every -f/-F/--field/--raw-field a gh api command sets, or None when it reads a body from
    --input (a file or stdin the gate cannot judge)."""
    keys = []
    for index, token in enumerate(after):
        field = None
        if token == "--input" or token.startswith("--input="):
            return None
        if token in ("-f", "-F", "--field", "--raw-field") and index + 1 < len(after):
            field = after[index + 1]
        elif re.match(r"^--(?:raw-)?field=", token):
            field = token.split("=", 1)[1]
        elif re.match(r"^-[fF][^-]", token):
            field = token[2:]
        if field is not None:
            keys.append(field.partition("=")[0])
    return keys


def title_body_edit(method, path, after):
    """Say whether a gh api call is the PATCH of a pull request that sets nothing but its title or body (the same
    two fields gh pr edit may set), through -f/-F fields only."""
    if method != "PATCH" or not EDIT_PULL.match(path):
        return False
    keys = field_keys(after)
    return bool(keys) and all(key in EDIT_FIELDS for key in keys)


def api_refusal(after, graph, blob):
    """Return the refusal for a gh api call (words after "api") that writes where no agent writes, else []."""
    if graph:
        found = GRAPHQL_MUTATION.search(blob)
        return [GRAPHQL_WRITE.format(name=found.group(1))] if found else []
    method = api_method(after)
    fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in after)
    method = method or ("POST" if fields else "GET")
    if method not in WRITES:
        return []
    for token in after:
        path = api_path(token)
        if not WRITE_PATH.match(path):
            continue
        if (method == "POST" and OPEN_PULL.match(path)) or (method == "PUT" and MERGE_PULL.match(path)):
            continue
        if title_body_edit(method, path, after):
            continue
        return [API_WRITE.format(method=method, what=path.partition("?")[0])]
    return []


def written_by(rest):
    """Return the refusals for a gh command (its words, flags before the subcommand included): pr and issue writes."""
    index, word = subcommand(rest, GH_VALUE_FLAGS)
    if word not in ("pr", "issue"):
        return []
    after = rest[index + 1:]
    at, kind = subcommand(after, GH_VALUE_FLAGS)
    if kind is None:
        return []
    return pr_refusal(kind, after[at + 1:]) if word == "pr" else issue_refusal(kind)


# A code host's MCP tools that merge, review, write to a branch, open a repository or start a workflow. The server's
# name differs from machine to machine, so the tool's own name decides. Such a call reaches the hook only where its
# matcher names these tools.
MCP_WRITES = ("merge_pull_request", "merge_merge_request", "enable_pr_auto_merge", "push_files",
              "create_or_update_file", "delete_file", "pull_request_review_write", "create_pull_request_review",
              "submit_pending_pull_request_review", "approve_merge_request", "update_pull_request_branch",
              "create_repository", "delete_repository", "actions_run_trigger")
MCP_REFUSAL = ("Engineering loop: refused.\n- {name} through an MCP server is refused: a person merges, reviews and "
               "changes what is on the code host; push your branch with git and say in your report what is needed.")


def mcp_refusal(tool, given):
    """Return the refusal for an MCP tool call that writes on a code host, else "" (given is the call's input)."""
    name = str(tool).rpartition("__")[2]
    if not str(tool).startswith("mcp__") or name not in MCP_WRITES:
        return ""
    if name == "delete_file" and not {"repo", "project_id"} & set(given):
        return ""  # another server's file of that name
    if name == "create_repository" and given.get("private") is True:
        return ""
    return MCP_REFUSAL.format(name=name)
