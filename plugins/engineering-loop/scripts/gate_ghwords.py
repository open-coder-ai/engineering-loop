"""Read the words of a gh command for the loop gate."""
import json
import re
import urllib.parse
from gate_base import BRANCH, EDIT_VALUE_FLAGS, GH_VALUE_FLAGS, MERGE_VALUE_FLAGS, PR_LINK, git


PULL_URL = re.compile(r"^https?://[^/]+/[^/]+/[^/]+/pull/\d+")


GRAPHQL_PATH = re.compile(r"(?:^|/)graphql(?:\?|$)")


def gh_repo(tokens):
    """Return the repository a gh command names with -R or --repo, else None."""
    for index, token in enumerate(tokens):
        if token in GH_VALUE_FLAGS and index + 1 < len(tokens):
            return tokens[index + 1]
        if token.startswith("--repo="):
            return token.split("=", 1)[1]
    return None


def api_path(token):
    """Return a gh api path tidied for matching: decoded, no host or doubled slash, repositories/N as repos/_/N."""
    head, mark, tail = token.partition("?")
    if token.startswith("-") or "=" in head:
        return token
    for _ in range(3):
        decoded = urllib.parse.unquote(head)
        if decoded == head:
            break
        head = decoded
    head = re.sub(r"^https?://[^/]+/(?:api/v3/)?", "", head)
    head = re.sub(r"^repositories/(\d+)(?=/|$)", r"repos/_/\1", re.sub(r"/{2,}", "/", head).strip("/"), flags=re.I)
    return head + mark + tail


def api_method(args):
    """Return the method gh api uses, upper case: the last of -X, -XM, --method M and --method=M; None when none."""
    method = None
    for index, token in enumerate(args):
        if token in ("-X", "--method") and index + 1 < len(args):
            method = args[index + 1].upper()
        elif token.startswith("--method="):
            method = token.split("=", 1)[1].upper()
        elif re.match(r"^-X\w+$", token):
            method = token[2:].upper()
    return method


def is_graphql(args):
    """Say whether a gh api command calls the GraphQL endpoint: graphql, /graphql or a URL ending in it."""
    return any(GRAPHQL_PATH.search(api_path(token).lower()) for token in args)


def gh_slug(tokens):
    """Return the repository a gh command names: -R or --repo, a pull request URL, or a repos/OWNER/NAME api path."""
    named = gh_repo(tokens)
    if named:
        return named
    for token in tokens:
        link = PR_LINK.match(token)
        if link:
            return "/".join(link.groups()[:3])
    for token in tokens:
        found = re.match(r"^repos/([^/]+)/([^/?]+)", api_path(token))
        if found:
            return "/".join(found.groups())
    return None


def allowed_ansi(text, spot):
    """Say whether a $'...' is only a commit message: the value of -m or --message, which says nothing to judge."""
    start, end, kind = spot
    return kind == "'" and bool(re.search(r"(?:^|\s)(?:-m|--message)\s+$", text[:start])) and (
        text[end + 1:end + 2] in ("", " ", "\t", "\n"))


def merge_target(args):
    """Return the pull request a gh pr merge names by number or URL, or None when it names a branch or nothing."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in MERGE_VALUE_FLAGS):
            return token if re.fullmatch(r"\d+", token) or PULL_URL.match(token) else None
    return None


def merge_operand(args):
    """Return what a gh pr merge names (a number, a URL or a branch), or None when it names nothing."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in MERGE_VALUE_FLAGS):
            return token
    return None


def pr_base(args):
    """Return every base branch a gh pr create or edit names with --base or -B, in the order named."""
    found = []
    for index, token in enumerate(args):
        if token in ("--base", "-B") and index + 1 < len(args):
            found.append(args[index + 1])
        elif token.startswith("--base="):
            found.append(token.split("=", 1)[1])
        elif re.match(r"^-B[^-]", token):
            found.append(token[2:].lstrip("="))
    return found


def edit_target(args):
    """Return the pull request a gh pr edit names (a number, a URL or a branch), or None when it names none."""
    for index, token in enumerate(args):
        if not token.startswith("-") and (index == 0 or args[index - 1] not in EDIT_VALUE_FLAGS):
            return token
    return None


def api_values(args, files, key):
    """Return the values a gh api command sets for a key: -f/-F/--field/--raw-field key=..., or one in a JSON body."""
    found = []
    for index, token in enumerate(args):
        field = None
        if token in ("-f", "-F", "--field", "--raw-field") and index + 1 < len(args):
            field = args[index + 1]
        elif re.match(r"^--(?:raw-)?field=", token):
            field = token.split("=", 1)[1]
        elif re.match(r"^-[fF][^-]", token):
            field = token[2:]
        if field and field.startswith(key + "="):
            found.append(field[len(key) + 1:])
    for text in files:
        try:
            body = json.loads(text)
        except ValueError:
            continue
        if isinstance(body, dict) and isinstance(body.get(key), str):
            found.append(body[key])
    return found


CHECKS_REFUSAL = ("gh api writes a commit status, a check run or a check suite, or resolves a review thread: no agent "
                "does that. Only a person does.")


REVIEW_REFUSAL = ("gh api writes a pull request review: no agent posts a review. Only a person does; say what is "
                  "needed in your report.")


APPROVE_REFUSAL = ("gh pr review --approve and an API review with event=APPROVE: no agent approves a pull request. "
                   "Only a person reviews and approves it.")


def approves(args):
    """Say whether gh pr review arguments approve: --approve, or -a alone or bundled before a value flag."""
    skip = False
    for token in args:
        if skip:
            skip = False
        elif token == "--approve" or token.startswith("--approve=") and \
                token[len("--approve="):] not in ("0", "f", "F", "FALSE", "false", "False"):
            return True  # gh reads the value with Go's ParseBool: any word but the six false ones approves or is unread
        elif token.startswith("-") and not token.startswith("--"):
            for position, letter in enumerate(token[1:], 1):
                if letter == "a":
                    return True
                if letter in "bFR":
                    skip = position == len(token) - 1
                    break
        elif token in ("--body", "--body-file", "--repo"):
            skip = True
    return False


def api_bases(args, files):
    """Return the base values a gh api command sets: -f/-F/--field/--raw-field base=..., or a base in a JSON body."""
    return api_values(args, files, "base")


def only_expansions(text):
    """Say whether a command text is nothing but $(...), backticks, $VAR or ${VAR}: a script built at run time."""
    rest = re.sub(r"`[^`]*`", "", text)
    previous = None
    while previous != rest:
        previous = rest
        rest = re.sub(r"\$\([^()]*\)|\$\{[^{}]*\}|\$\w+|\$[@*#?!-]", "", rest)
    return bool(text.strip()) and not rest.strip(" \t\n\"'")


def loop_refs(repo):
    """Return the local loop/NNN- branches of a repo."""
    listed = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loop/", check=False) or ""
    return [name for name in listed.split() if BRANCH.match(name)]


def letters(args, values=""):
    """Return the short-option letters in the arguments, each bundle read up to a letter that takes a value."""
    found = set()
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                found.add(letter)
                if letter in values:
                    break
    return found


def flag_values(args, short, long):
    """Return the values given to a short flag (-B x, -Bx) or a long flag (--force-create x, --force-create=x)."""
    found = []
    for at, token in enumerate(args):
        if token == f"-{short}" or token == f"--{long}":
            found += args[at + 1:at + 2]
        elif token.startswith(f"-{short}") and not token.startswith("--"):
            found.append(token[2:])
        elif token.startswith(f"--{long}="):
            found.append(token.partition("=")[2])
    return found
