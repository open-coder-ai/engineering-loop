"""Say why an action by tag is not one the project already uses in that way, with no more rights than there."""
import collections
import re

from guard_checks.base import split_lines
from guard_checks.supply_chain import commented, refs, sha_pinned

NAMED = re.compile(r"(?P<action>(?P<repo>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?)@(?P<tag>[^@]+)\Z")
TAG = re.compile(r"v?(\d{1,4}(?:\.\d+){0,3})\Z")  # a version; a branch may move without anybody releasing anything
WRITES = re.compile(r"""(?i)(?:([\w-]+)["']?\s*:\s*["']?)?(?<![\w-])write(-all)?(?![\w-])""")
SECRET = re.compile(r"(?i)(?<![\w-])secrets(?![\w-])[\s.\[\]'\":]*([\w-]*)")
EVENTS = re.compile(r"(?i)(?<![\w-])(?:pull_request_target|workflow_run|issue_comment|self-hosted|"
                    r"environment(?=[\"']?\s*:))(?![\w-])")
ESCAPED = re.compile(r"\\[xuU][0-9A-Fa-f]")
TOP = re.compile(r"""(?m)^["']?permissions["']?\s*:""")


def rights(text, workflow=True):
    """Return, counted, what a workflow asks for beyond reading: write rights, secrets, events that carry them. An
    action's own file has no rights line: it runs with its caller's."""
    text = split_lines(text)

    def said(kind):
        """Return the matches that stand in no comment; what an expression names counts wherever it stands."""
        for match in kind.finditer(text):
            start = text.rfind("\n", 0, match.start()) + 1
            if "${{" in text[start:match.start()] or not commented(text[start:match.start()]):
                yield match

    found = [f"{match[1] or 'something'}: write{match[2] or ''}" for match in said(WRITES)]
    found += [f"the secret {match[1] or '(all)'}" for match in said(SECRET)]
    found += [match[0].lower() for match in said(EVENTS)]
    found += ["a text written in escapes"] if ESCAPED.search(text) else []
    default = ["the default rights (no permissions line)"] if workflow and not TOP.search(text) else []
    return collections.Counter(found + default)


def uses(before):
    """Return [(file, action, repository, tag or pin)] of the actions the workflows held before the change."""
    found = []
    for path, text in before.items():
        for _, value, _ in refs(text):
            if match := NAMED.match(value):
                found.append((path, match["action"].casefold(), match["repo"].casefold(), match["tag"]))
    return found


def number(tag):
    """Return a version tag as numbers that compare, or None for any other name."""
    found = TAG.match(tag)
    return tuple(map(int, found[1].split("."))) if found else None


def older(one, other):
    """Say whether a version is older than another, compared as far as both are written: v4 is not older than v4.1."""
    return one[:len(other)] < other[:len(one)]


def doubt(value, file, before):
    """Return why this action by tag is not used as the project already does, or "". `before`: {path: text}."""
    match = NAMED.match(value)
    if not match:
        return "it is no action with a version tag"
    if number(match["tag"]) is None:
        return f"{match['tag']} is no version tag"
    action, held = match["action"].casefold(), uses(before)
    if any(repo == match["repo"].casefold() and sha_pinned(tag) for _, _, repo, tag in held):
        return f"the project pins {match['repo']} to a commit elsewhere"
    tags = {path: number(tag) for path, one, _, tag in held if one == action and number(tag)}
    if not tags:
        return f"the project's workflows did not use {match['action']} by a version tag before"
    if older(number(match["tag"]), min(tags.values())):
        return f"{match['tag']} is older than what the project uses"
    asked = rights(file.new, "/workflows/" in f"/{file.path}")
    models = [file.old] if file.old is not None else [before[path] for path in sorted(tags)]
    more = min((asked - rights(text) for text in models), key=lambda one: sum(one.values()))
    return f"the workflow asks for more than before: {', '.join(sorted(more))}" if more else ""
