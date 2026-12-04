"""Refuse every gh call that would move a project/ branch on the remote: a merge, a sync, a ref or contents write.

The gh half of gate_project: given a gh command the gate has already parsed (its subcommand word and the arguments
after it) and the repo's State, return the refusals. A gh command that can write a branch is read word by word, as
gh's flag parser (pflag) reads it; a flag it does not know, or a bool given a value, refuses the command.
"""
import json
import posixpath
import re
import urllib.parse

import gate_options
from gate_project_graphql import GRAPHQL_MOVES, graphql_names
from gate_project_names import UNREAD, Unread, is_project, on_branch, refusal

REPO_PATH = re.compile(r"(?:^|/)(?:repos/[^/]+/[^/]+|repositories/[^/]+)/(.*)\Z", re.I)
# The REST writes that move a branch: the endpoint, the path groups and fields that name a branch (None: refused
# whatever it names), and whether a missing field leaves the branch unread.
API_MOVES = ((re.compile(r"^pulls/\d+/(?:merge|update-branch)\Z|^transfer\Z", re.I), None, True),
             (re.compile(r"^merges\Z", re.I), ("base",), True),
             (re.compile(r"^merge-upstream\Z", re.I), ("branch",), True),
             (re.compile(r"^git/refs\Z", re.I), ("ref",), True), (re.compile(r"^git/refs/(.+)\Z", re.I), (1,), True),
             (re.compile(r"^branches/(.+)/rename\Z", re.I), (1, "new_name"), True),
             (re.compile(r"^contents/.+\Z", re.I), ("branch",), True))  # no branch named: the default branch
REPO_ROOT = re.compile(r"(?:^|/)(?:repos/[^/]+/[^/]+|repositories/[^/]+)\Z", re.I)  # the repository itself
REPO_FIELDS = ("name", "default_branch")  # a PATCH of these renames the repository or moves its default branch
REPO = {"R": "repo"}
# gh's own flags for the commands that can write a branch: {letter: name} and {name: takes a value}.
FLAGS = {
    "pr checkout": ({"b": "branch", "f": "force", **REPO}, {"branch": True, "force": False, "detach": False,
                                                            "recurse-submodules": False, "repo": True}),
    "pr close": ({"c": "comment", "d": "delete-branch", **REPO}, {"comment": True, "delete-branch": False,
                                                                   "repo": True}),
    "pr create": ({"a": "assignee", "B": "base", "b": "body", "F": "body-file", "d": "draft", "e": "editor",
                   "f": "fill", "H": "head", "l": "label", "m": "milestone", "p": "project", "r": "reviewer",
                   "T": "template", "t": "title", "w": "web", **REPO},
                  {"assignee": True, "base": True, "body": True, "body-file": True, "draft": False, "dry-run": False,
                   "editor": False, "fill": False, "fill-first": False, "fill-verbose": False, "head": True,
                   "label": True, "milestone": True, "no-maintainer-edit": False, "project": True, "recover": True,
                   "reviewer": True, "template": True, "title": True, "web": False, "repo": True}),
    "issue develop": ({"b": "base", "c": "checkout", "l": "list", "n": "name", **REPO},
                      {"base": True, "branch-repo": True, "checkout": False, "list": False, "name": True,
                       "repo": True}),
    "repo sync": ({"b": "branch", "s": "source"}, {"branch": True, "force": False, "source": True}),
}
API_FLAGS = ("method", "field", "raw-field", "header", "preview", "jq", "template", "input", "hostname", "cache",
             "include", "paginate", "silent", "verbose", "slurp", "help")
ALIASES = {"co": ("pr", "checkout")}  # gh's stock alias


def gh_refusals(word, args, state, read_file=None):
    """Return the refusals for a gh command that would move a project branch: a merge, a sync, an api write.

    read_file(path) returns the text of a file a value names with @ (gh api -F query=@q.graphql) or --input names,
    else None.
    """
    word, args = (ALIASES[word][0], [ALIASES[word][1], *args]) if word in ALIASES else (word, args)
    if word == "api":
        try:
            moved = api_moves(args, state, read_file)
        except Unread as error:
            return refusal(UNREAD.format(what=str(error)))
        return refusal(f"gh {moved}") if moved else []
    at = next((at for at, token in enumerate(args) if not token.startswith("-") and (
        at == 0 or args[at - 1] not in ("-R", "--repo"))), len(args))
    kind = {"co": "checkout"}.get(args[at], args[at]) if at < len(args) else None
    try:
        moved = moves(word, kind, args[:at] + args[at + 1:], state)
    except Unread as error:
        return refusal(UNREAD.format(what=str(error)))
    return refusal(f"gh {moved}") if moved else []


def moves(word, kind, rest, state):
    """Return how a gh command moves a project branch, else None."""
    if word == "pr" and kind in ("merge", "update-branch"):
        return f"pr {kind} merges into a branch the gate cannot see from a number"
    if word == "repo" and kind in ("delete", "rename"):
        return f"repo {kind} deletes or moves every branch of the repository, project branches too"
    if word == "repo" and kind == "edit" and any(token.partition("=")[0] == "--default-branch" for token in rest):
        return "repo edit --default-branch moves the default branch, where a write that names no branch lands"
    if f"{word} {kind}" not in FLAGS:
        return None
    flags = read_flags(f"{word} {kind}", rest)
    if kind == "checkout" and "detach" not in flags and is_project(flags.get("branch")):
        return "pr checkout writes a local branch named after the pull request's head (name it with -b)"
    if kind == "close" and "delete-branch" in flags:
        return "pr close --delete-branch deletes the pull request's head branch, which may be a project branch"
    if kind == "create" and "head" not in flags and on_branch(state.current, state):
        return f"pr create pushes the branch checked out {on_branch(state.current, state)} (name it with --head)"
    if kind == "develop" and "name" in flags and is_project(flags["name"]):
        return f"issue develop --name {flags['name']} makes a branch"
    if kind == "sync" and "branch" in flags and is_project(flags["branch"]):
        return f"repo sync --branch {flags['branch']}"
    return None


def read_flags(key, args):
    """Return {name: value or True} of a gh command's flags as pflag reads them (-dc x, -bx, -b=x, --name=x);
    raise Unread for a flag the table has not, a bool given a value, or a value flag with none."""
    letters, names = FLAGS[key]
    found, index = {}, 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            name, equals, value = token[2:].partition("=")
            if name not in names or equals and not names[name]:
                raise Unread(f"gh {key} {token}")
            if names[name] and not equals:
                if index >= len(args):
                    raise Unread(f"gh {key} {token} with no value")
                value, index = args[index], index + 1
            found[name] = value if names[name] else True
        elif token.startswith("-") and len(token) > 1:
            for at, letter in enumerate(token[1:], 1):
                name = letters.get(letter)
                if name is None:
                    raise Unread(f"gh {key} {token}")
                if not names[name]:
                    found[name] = True
                    continue
                rest = token[at + 1:].removeprefix("=")
                if not rest and index >= len(args):
                    raise Unread(f"gh {key} {token} with no value")
                found[name], index = (rest, index) if rest else (args[index], index + 1)
                break
    return found


def api_moves(args, state, read_file=None):
    """Return how a gh api call moves a project branch on the remote, else None.

    The endpoint is read as the server reads it: without its #fragment and ?query, percent-decoded, a full
    api.github.com URL or a repositories/<id>/ one. gh fills {branch} with the branch checked out.
    """
    options, operands = gate_options.gh_api(args)
    method = next((value.upper() for name, value in reversed(options) if name == "method" and value), None)
    fields = [(name, value or "") for name, value in options if name in ("field", "raw-field")]
    raw = (operands or [""])[0].partition("#")[0]
    path, _, query = raw.partition("?")
    path = posixpath.normpath("/" + urllib.parse.unquote(path)).lstrip("/")  # repos/o/r//merges, ./ read as the server
    named = {}  # every value given to a field, in the query and by -f/-F, repeated ones too: any may be the one used
    for key, given in urllib.parse.parse_qsl(query):
        named.setdefault(key, []).append(given)
    for name, value in fields:  # -F key=@file takes the value from a file: read it when the caller can, else unread
        key, _, given = value.partition("=")
        text = (read_file(given[1:]) if read_file else None) if name == "field" and given.startswith("@") else given
        named.setdefault(key, []).append(text)
    inputs = [value for name, value in options if name == "input"]
    body = body_of(inputs, read_file) if inputs else []  # with --input the body is the file; the fields go in the query
    for key, given in body or ():
        named.setdefault(key, []).append(given if isinstance(given, str) else None)
    files = body is None or any(None in values for values in named.values())
    written = (method or ("POST" if fields or files or inputs else "GET")) != "GET"
    graph = path.rstrip("/").lower().endswith("graphql")
    unknown = [name for name, _ in options if name not in API_FLAGS]
    if unknown and (written or graph):
        raise Unread(f"gh api --{unknown[0]}")
    if graph:
        if files or not named.get("query"):
            raise Unread("gh api graphql with its query in a file it cannot read, stdin or not given")
        return "api graphql, a mutation that writes a ref or merges" if any(GRAPHQL_MOVES.search(
            graphql_names(query)) for query in named["query"]) else None
    if "{branch}" in path + "".join(value or "" for values in named.values() for value in values):
        if not state.current:
            raise Unread("gh api {branch}, the branch checked out")
        path = path.replace("{branch}", state.current)
        named = {key: [value and value.replace("{branch}", state.current) for value in values]
                 for key, values in named.items()}
    if written and REPO_ROOT.search(path):
        if method == "DELETE":
            return f"api DELETE {path}, which deletes the repository, project branches too"
        if body is None:
            raise Unread(f"gh api {method or 'POST'} {path} with its body in a file it cannot read or stdin")
        if any(key in named for key in REPO_FIELDS):
            return f"api {method or 'POST'} {path}, which renames the repository or moves its default branch"
    endpoint = REPO_PATH.search(path) if written else None
    for pattern, keys, needed in API_MOVES:
        hit = pattern.match(endpoint.group(1)) if endpoint else None
        if not hit:
            continue
        if keys is None:
            return f"api {method or 'POST'} {path}, which merges into a branch it names by number or moves them all"
        branches = [name for key in keys for name in ([hit.group(key)] if isinstance(key, int) else
                                                      named.get(key) or [None])]
        if body is None and any(isinstance(key, str) for key in keys):
            raise Unread(f"gh api {method or 'POST'} {path} with its body in a file it cannot read or stdin")
        if any(name is None and (files or needed) for name in branches):
            raise Unread(f"gh api {method or 'POST'} {path} with its branch in a file, stdin or not named")
        moved = next((name for name in branches if name is not None and is_project(name)), None)
        if moved:
            return f"api {method or 'POST'} {path}, which moves {moved}"
    return None


def body_of(paths, read_file):
    """Return [(key, value)] of the JSON object gh api --input sends as the request body, every value of a repeated
    key, or None when the gate cannot read it: stdin, no reader, a file it cannot read, or no JSON object."""
    if len(paths) != 1 or paths[0] in ("-", "", None) or read_file is None:
        return None
    try:
        pairs = json.loads(read_file(paths[0]), object_pairs_hook=list)
    except (TypeError, ValueError):
        return None
    return pairs if isinstance(pairs, list) and all(isinstance(pair, tuple) for pair in pairs) else None
