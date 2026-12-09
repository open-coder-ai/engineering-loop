"""Check a pull-request body file for secrets, home-folder paths and agent attribution; print line and rule."""
import argparse
import os
import re
import stat
import sys
import time
import unicodedata

from guard_checks.base import ChangedFile, compiled, data
from guard_checks.secrets import secret_lines
from loop_md import console_replace, read_text, stop

MAX_SECONDS = 10
OVERLAP = 256  # a long line is read in windows of the guard's max_line that overlap by this much, as secret_lines does
SECRET_RULE = "secrets/credential-pattern"  # the guard's check id for the same patterns
ATTRIBUTION_RULE = "text/agent-attribution"  # a co-author trailer naming a model, or a link to an agent session
CO_AUTHOR = r"^[\s>*_-]*co-authored-by\s*:(?P<who>.*)$"
VENDOR_NOREPLY = {"noreply@anthropic.com", "noreply@openai.com"}  # exact addresses, compared whole and in lower case
FAMILIES = {"claude", "chatgpt", "gpt", "gemini", "copilot", "codex", "anthropic", "openai"}
TIER_FIRST = {"opus", "sonnet", "haiku", "fable"}
TIERS = TIER_FIRST | {"pro", "ultra", "flash", "nano", "mini", "turbo", "code", "codex", "latest", "preview", "max",
                      "plus", "ai", "agent", "assistant"}
FOLD_LINES = 4  # a trailer's value may continue on at most this many indented lines
AGENT_HOST = r"(?<![\w.@-])(?:https?://)?(?:www\.)?"  # a link may lack its scheme or carry www; not a longer host
SESSION_LINKS = (
    # a chat or share id is a UUID (36 characters); 16 or more keeps /chat/new and the like out
    AGENT_HOST + r"claude\.(?:ai|com)/(?:code/(?:session_|cse_)|session[_/])[\w-]",
    AGENT_HOST + r"claude\.(?:ai|com)/(?:chat|share)[_/][\w-]{16}",
    AGENT_HOST + r"claude\.(?:ai|com)/code/[\w-]{16,}",  # a session id without its prefix
    AGENT_HOST + r"(?:chatgpt\.com|chat\.openai\.com)/(?:share|c)/[\w-]",
)
HOME_FILE = "home_folder.json"  # in the guardrails data folder: the rule, the pattern and the generic names


def visible(line):
    """Return the line without format characters (zero-width and the like), which would hide a path from the pattern."""
    return line if line.isascii() else "".join(char for char in line if unicodedata.category(char) != "Cf")


def home_hit(line, pattern, generic, route):
    """Say whether a line names a person's home folder: a match whose name is not generic and is not a route."""
    line = visible(line)
    return any(found.group("name").rstrip(".").lower() not in generic
               and not re.search(route, line[max(0, found.start() - 32):found.start()])
               for found in pattern.finditer(line))


def version_token(token):
    """Say whether a token is digits with at most one trailing letter, such as 5 or 4o."""
    digits = token[:-1] if token[-1:].isalpha() and len(token) > 1 else token
    return digits.isascii() and digits.isdigit()


def model_name(name):
    """Say whether a name is a product or model name: tokens only, no pattern, so the time is linear in its length."""
    for mark in "([":
        name = name.split(mark, 1)[0]
    tokens = name.lower().replace(".", " ").replace("_", " ").replace("-", " ").split()
    if tokens[:1] == ["github"]:
        tokens = tokens[1:]
    if not tokens:
        return False
    if tokens[0] in FAMILIES:
        return all(token in TIERS or token in FAMILIES or version_token(token) for token in tokens[1:])
    return tokens[0] in TIER_FIRST and len(tokens) > 1 and all(version_token(token) for token in tokens[1:])


def named_as_a_model(who):
    """Say whether a trailer's value is a vendor no-reply address, or a name that is a product or a model."""
    who = who.strip()
    start = who.rfind("<")
    if start >= 0 and who.endswith(">"):
        who, address = who[:start], who[start + 1:-1]
        if address.strip().lower() in VENDOR_NOREPLY:
            return True
    return model_name(who.strip().strip("\"'`").strip())


def attribution_hit(line):
    """Say whether a line is a co-author trailer for a model, or holds a link to an agent session.

    The line may carry its trailer's folded continuation after a newline (see folded); links are read in the first
    line only, as the continuation lines are checked as lines of their own.
    """
    line, _, rest = visible(line).partition("\n")
    trailer = re.match(CO_AUTHOR, line, re.IGNORECASE)
    alone = trailer.group("who").strip() if trailer else ""
    joined = " ".join([alone] + rest.split("\n")).strip() if rest else alone
    # the line alone is judged as before; the joined form only adds refusals
    return bool(trailer and (named_as_a_model(alone) or named_as_a_model(joined))) \
        or any(re.search(pattern, line, re.IGNORECASE) for pattern in SESSION_LINKS)


def folded(lines, index):
    """Return the line at index with the indented lines that continue a co-author trailer, joined by newlines."""
    line, end = lines[index], index + 1
    if re.match(CO_AUTHOR, visible(line), re.IGNORECASE):
        while end < len(lines) and end - index <= FOLD_LINES and lines[end][:1] in (" ", "\t") and lines[end].strip():
            end += 1
    return "\n".join(lines[index:end])


def pieces(lines, size_cap):
    """Yield (first line number, text) pieces of at most size_cap characters: whole lines, or windows of a long line.

    A long line's windows are the guard scanner's own (size_cap long, OVERLAP apart), so nothing it finds is lost.
    """
    batch, size, first = [], 0, 1
    for number, line in enumerate(lines, 1):
        if len(line) > size_cap:
            if batch:
                yield first, "\n".join(batch)
            batch, size, first = [], 0, number + 1
            for start in range(0, len(line), size_cap - OVERLAP):
                yield number, line[start:start + size_cap]
            continue
        if batch and size + len(line) + 1 > size_cap:
            yield first, "\n".join(batch)
            batch, size, first = [], 0, number
        batch.append(line)
        size += len(line) + 1
    if batch:
        yield first, "\n".join(batch)


def hits(text, deadline, clock=time.monotonic):
    """Return the sorted (line number, rule) pairs of a text; stop when clock() is past the deadline before a piece."""
    rules, lines, found = data(HOME_FILE), text.split("\n"), set()
    home, route = compiled(HOME_FILE), rules["route_before"]
    generic = {name.lower() for name in rules["generic_names"]}
    found.update((number, rules["rule"]) for number, line in enumerate(lines, 1)
                 if home_hit(line, home, generic, route))
    found.update((number, ATTRIBUTION_RULE) for number in range(1, len(lines) + 1)
                 if attribution_hit(folded(lines, number - 1)))
    for first, piece in pieces(lines, data("secret_patterns.json")["max_line"]):
        if clock() > deadline:
            stop(f"cannot check: the scan took over {MAX_SECONDS} s")
        found.update((first + number - 1, SECRET_RULE)
                     for number, _ in secret_lines(ChangedFile("body", None, piece, "added")))
    if clock() > deadline:
        stop(f"cannot check: the scan took over {MAX_SECONDS} s")
    return sorted(found)


def main(argv=None):
    """Read the body file, print each hit's line and rule, and exit 1 on any hit (2: cannot check)."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("body", help="the pull-request body file (a regular file)")
    args = parser.parse_args(argv)
    try:
        regular = stat.S_ISREG(os.stat(args.body).st_mode)
    except OSError as error:
        stop(f"cannot read {args.body}: {error.strerror}")
    if not regular:
        stop(f"cannot check {args.body}: it is not a regular file")
    try:
        text = read_text(args.body)
    except UnicodeDecodeError:
        stop(f"cannot check {args.body}: it is not UTF-8")
    found = hits(text, time.monotonic() + MAX_SECONDS)
    for number, rule in found:
        print(f"line {number}: {rule}")
    print(f"{len(found)} hit(s)" if found else "no secret-shaped value, home-folder path or agent attribution found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
