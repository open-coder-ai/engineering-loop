"""The two holds of a lead's last message: it says more than the facts, or leaves what is open unnamed."""
import os
import re

import lean_end
import lean_end_claims
import lean_end_git
import lean_end_who
from lean_end_facts import fill, timed_out


def said(message, *names):
    """Say whether the message holds one of the names, whatever its case and line breaks."""
    text = " ".join(message.split()).lower()
    return any(name and " ".join(str(name).split()).lower() in text for name in names)


def unnamed(message, facts, rows):
    """Return what is open and the message does not name: point ids, test names, a secret, a reader's row."""
    old, missing = facts.get("old_tests") or {}, []
    if said(message, lean_end.headline(facts)):
        points, broken = [], []
    else:
        points = [point for point in facts.get("points") or [] if point["state"] != "shown"]
        broken = [*(old.get("broken") or []), *(row["test"] for row in facts.get("unasked") or [])]
        if facts.get("secrets") and not said(message, "secret"):
            missing.append("the secret")
        if timed_out(facts) is not None and not re.search(r"(?i)did(?: not|n't) (?:end|finish)|timed out", message):
            missing.append("that the tests did not end")
    for point in points:
        named = re.search(rf"(?i)(?<![\w-]){re.escape(point['id'])}(?![\w])", message)
        if not named and not said(message, " ".join(point["text"].split()[:4])):
            missing.append(point["id"])
    missing += [name for name in broken if not said(message, name, str(name).split("::")[-1].strip("`"))]
    for row in rows:  # "file:line says"
        place, _, words = row.partition(" ")
        if not said(message, place.rsplit(":", 1)[0], " ".join(words.split()[:4])):
            missing.append(f"the second reader's finding at {place}")
    return missing


def last_words(spec):
    """Return the words the end printed, as the run summary holds them, or ''."""
    try:
        with open(os.path.join(spec, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read().split("\n", 2)[2].strip()
    except (OSError, IndexError):
        return ""


def over(spec, facts, message):
    """Return the hold for a run that is over whose message leaves something open unnamed, or ''."""
    import lean_record
    asks = message.rstrip(" *_`\"')").endswith("?")
    if asks or (lean_record.get(spec, "pr") or {}).get("over") != facts.get("tree"):
        return ""
    words = last_words(spec)
    if not words:
        return ""
    missing = unnamed(message, facts, lean_end_git.barred(spec, facts, lean_record.get(spec, "reader")))
    return fill("say_missing", what=", ".join(missing), words=words) if missing else ""


def too_much(spec, facts, message):
    """Return the hold for a message that says more than the facts, or ''."""
    import lean_record
    who = lean_end_who.seen(spec, lean_record.get(spec, "choice"))
    written = lean_end.block(facts, who, lean_record.get(spec, "reader"))
    words = "\n".join(written.splitlines()[1:-1]).replace("**", "")
    # the program's own lines, a reader's words among them, are never held against the lead who repeats them
    own = [*lean_end.own_lines(facts), *written.splitlines(), *words.splitlines(), *last_words(spec).splitlines()]
    why = lean_end_claims.refused(message, facts, own)
    return fill("say_more", why="\n".join(f"- {line}" for line in why), words=words) if why else ""
