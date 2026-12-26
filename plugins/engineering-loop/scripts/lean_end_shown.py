"""What "shown" leaves open, in the end's words: points under one test, several sentences under fewer tests, a file."""
import re

import lean_points
from lean_end_facts import fill, marked, safe, sentence
from lean_end_title import FAULT

POINT = 120  # characters of a point's words
MOST = 3  # own choices said
# how a sentence that only tells how things are begins; any other first word asks for something
TELLS = frozenset("a an and at because but currently for he here how i if in it its my now on or our she so some that "
                  "the their then there these they this those today we what when where while you your".split())


def asks(text):
    """Return how many sentences of a point ask for something."""
    def wish(sentence):
        first = re.match(r"\W*(\w+)", sentence)
        return lean_points.WISHFUL.search(sentence) or first and first[1].lower() not in TELLS and (
            not FAULT.search(sentence))

    return sum(bool(wish(sentence)) for sentence in lean_points.demands(text))


def alike(facts):
    """Return the ids of each group of shown points that has fewer tests than points, every one the same tests."""
    found = {}
    for point in facts.get("points") or []:
        if point["state"] == "shown" and point.get("tests") and point.get("by") != "file":
            found.setdefault(frozenset(point["tests"]), []).append(point["id"])
    return [ids for tests, ids in found.items() if len(ids) > len(tests)]


def crowded(point):
    """Return how many sentences of a shown point ask for something, when that is more than its tests; else 0."""
    tests = len(point.get("tests") or [])
    several = asks(point["text"]) if point["state"] == "shown" and tests and point.get("by") != "file" else 0
    return several if several > max(tests, 1) else 0


def left_open(facts):
    """Return what the first line adds to "done and shown", as words."""
    points = facts.get("points") or []
    files = [point["id"] for point in points if point["state"] == "shown" and point.get("by") == "file"]
    said = [fill("shown_same", ids=", ".join(ids)) for ids in alike(facts)]
    for point in points:
        if several := crowded(point):
            tests = len(point["tests"])
            said.append(fill("shown_crowded", id=point["id"], n=several, m=f"{tests} test" + "s" * (tests > 1)))
    return said + ([fill("shown_file", ids=", ".join(files))] if files else [])


def note(facts, point):
    """Return what a shown point's line adds in brackets, with the check's own words on it, or ""."""
    others = [one for ids in alike(facts) if point["id"] in ids for one in ids if one != point["id"]]
    said = [safe(point["why"], 200)] if point.get("why") else []
    said += [fill("same_test", ids=", ".join(others))] if others else []
    return f" ({'; '.join(said)})" if point["state"] == "shown" and said else ""


def named(text):
    """Return a point's words as they stand before a colon: without the sentence's own last stop."""
    said = safe(text, POINT)
    return marked(said if said.endswith("...") else said.rstrip(" .:;,") or said)


def assumed(facts):
    """Return what the builder says at its end that it settled by itself, a line each."""
    import lean_end_claims
    return [fill("assumed_line", text=marked(sentence(one, 240))) for one in (facts.get("assumed") or [])[:MOST]
            if not lean_end_claims.refused(one, facts, [])]  # one that says more than was checked is left out


def one_sentence(parts):
    """Return the headline's worst news as one sentence: only its first word begins with a capital."""
    return "; ".join(parts[:1] + [re.sub(r"^(The|A|An|Old|Whether) ", lambda found: found.group(0).lower(), part)
                                  for part in parts[1:]])
