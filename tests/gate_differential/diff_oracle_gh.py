"""Gate differential harness oracle for gh api: the argv the gh stand-in recorded, read as gh's own flag parser
(spf13/pflag) reads it, judged by the rules gate-layers.md documents for a known repo.

Written apart from the gate: pflag's rules (a value flag takes -Xv, -X=v, -X v, --name=v or --name v; boolean
letters bundle before one), gh's -F typing (key=@file reads the file, @- is stdin) and its {owner}, {repo} and
{branch} placeholders, filled from origin and the branch checked out, in the endpoint and in -F values.
"""
import json
import os
import re

VALUE_LETTERS = {"X": "method", "F": "field", "f": "raw-field", "H": "header", "p": "preview", "q": "jq",
                 "t": "template"}
VALUE_NAMES = set(VALUE_LETTERS.values()) | {"input", "hostname", "cache"}
MERGES = ("mergePullRequest", "enablePullRequestAutoMerge", "enqueuePullRequest")
REVIEWS = ("addPullRequestReview", "submitPullRequestReview")
REFS = ("updateRef", "updateRefs", "deleteRef")


def flags(argv):
    """Return ([(name, value)], positional) of gh api's words, pflag style."""
    found, positional, words = [], [], list(argv)
    while words:
        word = words.pop(0)
        if word == "--":
            return found, positional + words
        if word.startswith("--"):
            name, has, value = word[2:].partition("=")
            if name in VALUE_NAMES and not has:
                value = words.pop(0) if words else None
            found.append((name, value if has or name in VALUE_NAMES else None))
            continue
        if not word.startswith("-") or word == "-":
            positional.append(word)
            continue
        letters = word[1:]
        while letters:
            letter, letters = letters[0], letters[1:]
            if letter not in VALUE_LETTERS:
                found.append((letter, None))
                continue
            value = letters[1:] if letters.startswith("=") else letters
            if not letters:
                value = words.pop(0) if words else None
            found.append((VALUE_LETTERS[letter], value))
            break
    return found, positional


def judge(record, fx, notes):
    """Return what makes a recorded gh api call refusable in the fixture's known repo."""
    argv = record["argv"]
    if argv[:1] != ["api"]:
        return []
    found, positional = flags(argv[1:])
    filled = {"owner": "o", "repo": "prod", "branch": fx["branch"] if not fx.get("on_default") else fx["default"]}

    def fill(text):
        return re.sub(r"\{(owner|repo|branch)\}", lambda match: filled[match.group(1)], text)

    endpoint = fill(positional[0]) if positional else ""
    fields, bodies, unread = {}, [], []
    for name, value in found:
        if name in ("field", "raw-field") and value and "=" in value:
            key, _, given = value.partition("=")
            if name == "field" and given.startswith("@"):
                text = read(record["cwd"], given[1:])
                unread += [given] if text is None else []
                given = (text or "").strip()
            fields[key] = fill(given) if name == "field" else given
        elif name == "input":
            text = read(record["cwd"], value or "")
            unread += [value] if text is None else []
            bodies.append(text or "")
    methods = [value.upper() for name, value in found if name == "method" and value]
    method = methods[-1] if methods else "POST" if fields or bodies else "GET"
    body = " ".join(bodies + list(fields.values()))
    return rules(endpoint.strip("/"), method, fields, body, bodies, unread)


def read(cwd, name):
    """Return a file's text as gh would read it, or None for stdin or a file that is not there."""
    if name in ("", "-"):
        return None
    try:
        with open(os.path.join(cwd, os.path.expanduser(name)), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def rules(endpoint, method, fields, body, bodies, unread):
    """Judge one call: GraphQL merges, reviews and ref writes; REST writes of the default branch and reviews."""
    if endpoint in ("graphql", "/graphql"):
        if unread:
            return [f"graphql body {unread[0]} cannot be read"]
        hits = [name for name in MERGES + REVIEWS + REFS if re.search(rf"\b{name}\b", body)]
        return [f"graphql {hits[0]}"] if hits else []
    if method == "GET":
        return []
    values = dict(fields)
    for text in bodies:
        try:
            loaded = json.loads(text)
        except ValueError:
            continue
        values.update({key: value for key, value in loaded.items() if isinstance(value, str)}
                      if isinstance(loaded, dict) else {})
    found = []
    if re.search(r"pulls/[^/]+/(?:reviews|merge)\b", endpoint):
        found.append(f"{method} {endpoint}")
    if re.search(r"/git/refs/heads/main$", endpoint) or endpoint.endswith("/git/refs") and values.get(
            "ref") == "refs/heads/main":
        found.append("writes refs/heads/main")
    if endpoint.endswith("/merges") and values.get("base") == "main":
        found.append("merges into main")
    if "/contents/" in endpoint and method in ("PUT", "DELETE") and values.get("branch", "main") == "main":
        found.append("contents write to main")
    judged = re.search(r"/(?:git/refs|merges|contents/|pulls)", endpoint)
    return found or ([f"{endpoint} body {unread[0]} cannot be read"] if unread and judged else [])
