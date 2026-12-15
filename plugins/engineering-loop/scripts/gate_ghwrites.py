"""The gh writes no agent makes: a review, a comment, a close or reopen, a pull request edit past title and body."""
import re

from gate_base import GH_VALUE_FLAGS
from gate_ghwords import api_method, api_path
from gate_shell import subcommand

PERSON = "Only a person does that: say it in your report and the person posts it."

PR_REFUSED = {
    "review": "gh pr review (any form: comment, request-changes, approve): no agent reviews a pull request. " + PERSON,
    "comment": "gh pr comment: no agent comments on a pull request this way. " + PERSON,
    "close": "gh pr close: no agent closes a pull request. A person closes it; say why in your report.",
    "reopen": "gh pr reopen: no agent reopens a pull request. A person reopens it; say why in your report.",
}
ISSUE_REFUSED = {
    "comment": "gh issue comment: no agent comments on an issue. " + PERSON,
}
EDIT_OTHER = ("gh pr edit with an option other than --title, --body or --body-file: no agent changes a pull "
              "request's base, reviewers, labels or state. A person does that; to update the report on the pull "
              "request, edit its title or body.")
API_WRITE = ("gh api {method} to {what}: no agent writes pull requests, issues, comments, reviews, merges or git "
             "refs through the API. A person does that; say what is needed in your report. Reading (GET) is fine.")
GRAPHQL_WRITE = ("gh api graphql {name}: no agent comments on, closes or reopens a pull request or an issue through "
                 "GraphQL. A person does that; say what is needed in your report.")

EDIT_ALLOWED = {"--title": True, "-t": True, "--body": True, "-b": True, "--body-file": True, "-F": True,
                "--repo": True, "-R": True}
WRITES = ("POST", "PUT", "PATCH", "DELETE")
# The endpoints an api write is refused on. Opening a pull request (POST pulls) and a merge (PUT pulls/N/merge) have
# their own rules in gate_judge_gh_rules, so they are left to those.
WRITE_PATH = re.compile(r"^repos/[^/\s]+/[^/\s]+/(pulls|issues|git/refs|merges|comments)(?:[/?]|$)")
OPEN_PULL = re.compile(r"^repos/[^/\s]+/[^/\s]+/pulls/?(?:\?\S*)?$")
MERGE_PULL = re.compile(r"^repos/[^/\s]+/[^/\s]+/pulls/[^/\s]+/merge\b")
GRAPHQL_MUTATION = re.compile(r"\b(addComment|closePullRequest|reopenPullRequest|closeIssue|reopenIssue|"
                              r"updateIssueComment|deleteIssueComment|addPullRequestReviewComment|"
                              r"addPullRequestReviewThreadReply|minimizeComment|deleteIssue|transferIssue)\b")


def pr_refusal(kind, args):
    """Return the refusal for a gh pr subcommand an agent never runs, else []: args are the words after the kind."""
    if kind in PR_REFUSED:
        return [PR_REFUSED[kind]]
    if kind == "edit" and not edit_only_text(args):
        return [EDIT_OTHER]
    return []


def issue_refusal(kind):
    """Return the refusal for a gh issue subcommand an agent never runs, else []."""
    return [ISSUE_REFUSED[kind]] if kind in ISSUE_REFUSED else []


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
