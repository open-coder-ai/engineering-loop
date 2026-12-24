"""The title: the request's first sentence that can stand in a quoted line, no value changed, never cut with dots,
and the type a conventional commit subject starts with when the settings ask for one."""
import os
import re
import unicodedata

import lean_limits
import lean_points
import lean_points_text
from lean_facts_tree import is_side
from loop_md import read_text

HAS_TYPE = re.compile(r"(?i)^(?:feat|fix|docs|test|chore|refactor|perf|build|ci|style|revert)(?:\([^)]*\))?: ")
FAULT = re.compile(r"(?i)\b(?:fix(?:es)?|bug|broken|crash(?:es|ing)?|wrong(?:ly)?|fails?|failing|regression"
                   r"|(?:does not|doesn't) work)\b")
DOCS = re.compile(r"(?i)\.(?:md|rst|adoc)$|^docs/|(?:^|/)(?:readme|changelog|contributing)(?:\.[a-z]+)?$")
LIMIT = 65
ENDS = re.compile(r"(?<!e\.g\.)(?<!i\.e\.)(?<!etc\.)(?<!vs\.)(?<!cf\.)(?<=[.!?;])\s+|(?<=[。！？；])")
AROUND = "\"'`“”‘’«»[]{}<>*!?;。！？；"  # stand around a word and are no part of its value
ALLOWED = re.compile(r"[\w .,:/()+’-]")


def asked(settings):
    """Say whether the settings file names conventional commit subjects."""
    text = read_text(settings) if os.path.isfile(settings) else ""
    found = re.search(r"(?m)^-\s*Commit subjects:[ \t]*(.*)$", text)
    return bool(found) and found[1].strip().strip("`[]").lower().startswith("conventional")


def kind(ctx, request, title, facts):
    """Return feat, fix, docs or test, or "" when none is asked for or the title has one."""
    if not asked(ctx.settings) or HAS_TYPE.match(title):
        return ""
    changed = (facts.get("files") or {}).get("changed") or []
    if changed and all(DOCS.search(name) for name in changed):
        return "docs"
    if changed and all(is_side(name) for name in changed):
        return "test"
    return "fix" if FAULT.search(request) else "feat"


def sentences(request, background):
    """Yield the sentences of a request that ask for something, the first first."""
    for line in lean_points_text.prose(request):
        bare = line.strip()
        if bare.startswith("#"):
            bare = bare.strip("#").strip()
            bare = "" if lean_points_text.SECTION.match(bare) else bare
        elif item := lean_points.ITEM.match(line):
            bare = line[item.end():].strip()
        if re.fullmatch(r"-{3,}|\*{3,}|Issue #\d+", bare):
            continue
        for sentence in ENDS.split(bare):
            if (lean_points.content(sentence) - lean_points.FILLED and not lean_limits.only_a_limit(sentence)
                    and not any(lean_points.within(sentence, one) for one in background)):
                yield sentence


def quotable(sentence):
    """Return the words of a sentence as they can stand in a quoted line, or None when a value would change.

    A word with a sign that cannot stand there is left out whole; one that holds a number gives the sentence up.
    """
    kept = []
    for word in sentence.split():
        word = re.sub(r"(?<=\w)['‘](?=\w)", "’", word.strip(AROUND)).rstrip(".")
        word = "".join(" " if ord(sign) > 127 and unicodedata.category(sign)[0] == "P" and sign != "’" else sign
                       for sign in word).strip()
        if all(ALLOWED.match(sign) for sign in word):
            kept += word.split()
        elif any(sign.isdigit() for sign in word) and not re.fullmatch(r"\(?#\d+\)?[.,:]?", word):
            return None
    return kept


def parts_a_name(words, at):
    """Say whether a cut before words[at] would part a name of several words."""
    def capital(n):
        return 0 < n < len(words) and words[n][:1].isupper()

    if capital(at - 1) and capital(at):
        return True
    return any(words[n:n + 1] == ["and"] and capital(n - 1) and capital(n + 1) for n in (at, at - 1))


def shortened(words, limit):
    """Return the words within the limit: cut at the last joint, else after the last whole word; no dots."""
    if len(" ".join(words)) <= limit:
        return " ".join(words)
    fits = [at for at in range(1, len(words)) if len(" ".join(words[:at])) <= limit and not parts_a_name(words, at)]
    joints = [at for at in fits if at >= 3 and (words[at - 1].endswith(",") or words[at] in ("and", "with")
                                                or words[at:at + 2] == ["so", "that"])]
    at = max(joints or fits, default=0)
    return " ".join(words[:at]) if at else words[0][:limit]


def newest(request, points, wishes):
    """Return the words of the newest wish that changed or took out a point: an older sentence may no longer hold."""
    import lean_wish  # here: the wish loads the steps' own modules
    versions = [*(wish["points"] for wish in wishes), points]
    texts = [*(wish["request"] for wish in wishes), request]
    for at in reversed(range(len(wishes))):
        if any(row["how"] != "added" for row in lean_wish.changes(versions[at:at + 2])):
            return [one for one in sentences(texts[at + 1], [texts[at]]) if not lean_wish.TAKES_BACK.match(one)]
    return []


def title(ctx, request, background, facts, refused, wished=()):
    """Return the title of the commit and of the pull request."""
    said = [*wished, *sentences(request, background)]
    words = next((found for found in map(quotable, said) if found), None)
    if not words or refused(" ".join(words), facts):
        words = [ctx.feature]
    named = kind(ctx, request, " ".join(words), facts)
    prefix = f"{named}: " if named else ""
    return prefix + shortened(words, LIMIT - len(prefix)).rstrip(" .,:;-")
