"""Refuse every gh call that would move a project/ branch on the remote: a merge, a sync, a ref or contents write.

The gh half of gate_project: given a gh command the gate has already parsed (its subcommand word and the arguments
after it) and the repo's gate_project.State, return the refusals. Reads and pull request creation with --head pass.
"""
import posixpath
import re
import urllib.parse

import gate_options
from gate_project_names import UNREAD, is_project, on_branch, refusal, words

# Every GraphQL mutation that writes a ref or merges: refused by name, as most take an opaque id.
GRAPHQL_MOVES = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|"
                           r"updatePullRequestBranch|updateRefs?|deleteRef|createRef|mergeBranch|createCommitOnBranch|"
                           r"createLinkedBranch|revertPullRequest)\b")
REPO_PATH = re.compile(r"(?:^|/)(?:repos/[^/]+/[^/]+|repositories/[^/]+)/(.*)$", re.I)
# The REST writes that move a branch: the endpoint, and the field that names the branch (None: it cannot be named).
API_MOVES = ((re.compile(r"^pulls/\d+/(?:merge|update-branch)$", re.I), None, True),
             (re.compile(r"^merges$", re.I), "base", True), (re.compile(r"^merge-upstream$", re.I), "branch", True),
             (re.compile(r"^git/refs$", re.I), "ref", True), (re.compile(r"^git/refs/(.+)$", re.I), 1, True),
             (re.compile(r"^branches/(.+)/rename$", re.I), 1, True),
             (re.compile(r"^contents/.+$", re.I), "branch", False))


def gh_refusals(word, args, state):
    """Return the refusals for a gh command that would move a project branch: a merge, a sync, an api write."""
    kind = (words(args, ("-R", "--repo")) or [None])[0]
    flag = value_of(args, ("-H", "--head") if kind == "create" else ("-b", "--branch"))
    if word == "pr" and kind in ("merge", "update-branch"):
        return refusal(f"gh pr {kind} merges into a branch the gate cannot see from a number")
    if word == "pr" and kind == "checkout" and "--detach" not in args and is_project(flag):
        return refusal("gh pr checkout writes a local branch named after the pull request's head (name it with -b)")
    if word == "pr" and kind == "create" and flag is None and on_branch(state.current):
        return refusal(f"gh pr create pushes the branch checked out {on_branch(state.current)} (name it with --head)")
    if word == "repo" and kind == "sync" and flag is not None and is_project(flag):
        return refusal(f"gh repo sync --branch {flag}")
    if word == "pr" and kind == "close" and ({"-d", "--delete-branch"} & set(args) or value_of(args, (
            "--delete-branch",)) not in (None, "false")):
        return refusal("gh pr close --delete-branch deletes the pull request's head branch, which may be one")
    name = value_of(args, ("-n", "--name"))
    if word == "issue" and kind == "develop" and name is not None and is_project(name):
        return refusal(f"gh issue develop --name {name} makes a branch")
    moved = api_moves(args, state) if word == "api" else None
    return refusal(f"gh api {moved}") if moved else []


def value_of(args, flags):
    """Return the last value given to one of a gh command's flags, as pflag reads it: -b x, -bx, -b=x, --branch x,
    --branch=x; else None."""
    found = None
    for at, token in enumerate(args):
        if token in flags and at + 1 < len(args):
            found = args[at + 1]
        elif token.startswith(tuple(flag + "=" for flag in flags if flag.startswith("--"))):
            found = token.partition("=")[2]
        elif any(token.startswith(flag) and token != flag for flag in flags if not flag.startswith("--")):
            found = token[2:].removeprefix("=")
    return found


def api_moves(args, state):
    """Return how a gh api call moves a project branch on the remote, else None.

    gh fills {branch} in the endpoint and the fields with the branch checked out, so it is read as that branch.
    """
    options, operands = gate_options.gh_api(args)
    method = next((value.upper() for name, value in reversed(options) if name == "method" and value), None)
    fields = [value or "" for name, value in options if name in ("field", "raw-field")]
    files = any(name == "input" for name, _ in options) or any(value.partition("=")[2].startswith("@")
                                                               for name, value in options if name == "field" and value)
    path, _, query = urllib.parse.unquote((operands or [""])[0]).partition("?")
    path = posixpath.normpath("/" + path).lstrip("/")  # the server reads repos/o/r//merges and ./ as repos/o/r/merges
    named = dict(urllib.parse.parse_qsl(query))
    for name, value in options:  # -F key=@file reads the value from a file the gate does not read: unread
        key, _, given = (value or "").partition("=")
        named.update({key: None if name == "field" and given.startswith("@") else given} if name in (
            "field", "raw-field") else {})
    if path.strip("/").endswith("graphql"):
        if files:
            return UNREAD.format(what="a GraphQL call that reads its query or values from a file or stdin")
        return "a GraphQL mutation that writes a ref or merges" if GRAPHQL_MOVES.search(" ".join(args)) else None
    if "{branch}" in path + "".join(value or "" for value in named.values()):
        if not state.current:
            return UNREAD.format(what="{branch}, the branch checked out")
        path = path.replace("{branch}", state.current)
        named = {key: value and value.replace("{branch}", state.current) for key, value in named.items()}
    if (method or ("POST" if fields or files else "GET")) == "GET":
        return None
    endpoint = REPO_PATH.search(path.strip("/"))
    for pattern, key, needed in API_MOVES:
        hit = pattern.match(endpoint.group(1)) if endpoint else None
        if not hit:
            continue
        name = hit.group(key) if isinstance(key, int) else named.get(key) if key else None
        if key and name is None and (files or needed):
            return UNREAD.format(what=f"{method or 'POST'} {path} with its branch in a file, stdin or not named")
        if key is None or name is not None and is_project(name):
            return f"{method or 'POST'} {path}, which moves {name or 'a branch it names by number'}"
    return None
