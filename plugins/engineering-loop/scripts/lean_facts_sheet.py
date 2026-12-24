"""Read points.md and shown.md, the two files the lead and the builder write, as data."""
import os
import re

from loop_md import read_text

POINT = re.compile(r"(?m)^(P\d+):[ \t]*(.*)$")


def read_points(run):
    """Return (the request's points [(id, text)], the Files line, the whole text) of points.md."""
    path = os.path.join(run, "points.md")
    text = read_text(path) if os.path.isfile(path) else ""
    files = re.search(r"(?m)^Files:[ \t]*(.*)$", text)
    return list(dict(POINT.findall(text)).items()), files.group(1) if files else "", text


MORE = re.compile(r";\s*(changes|removes):")


def listed(value):
    """Return the test names of a comma-separated list; a comma inside [parameters] is part of the name."""
    names = [one.strip(" `").replace("\\", "/") for one in re.split(r",(?![^\[]*\])", value)]
    return [one for one in names if one]


def read_touched(run):
    """Return the old tests shown.md names under a point: [(point, "altered" or "removed", name)]."""
    path, found = os.path.join(run, "shown.md"), []
    for number, value in POINT.findall(read_text(path) if os.path.isfile(path) else ""):
        pieces = MORE.split(value)
        for word, names in zip(pieces[1::2], pieces[2::2]):
            found += [(number, {"changes": "altered", "removes": "removed"}[word], name) for name in listed(names)]
    return found


def read_shown(run):
    """Return {id: (kind, value)}: ("tests", [names]), ("not-done", why) or ("no-test", why)."""
    path, found = os.path.join(run, "shown.md"), {}
    for number, value in POINT.findall(read_text(path) if os.path.isfile(path) else ""):
        value = MORE.split(value)[0].strip(" ;")
        if said := re.match(r"(?i)not[ -]done\b:?\s*(.*)", value):
            found[number] = ("not-done", said.group(1))
        elif said := re.match(r"(?i)no[ -]test\b:?\s*(.*)", value):
            found[number] = ("no-test", said.group(1))
        else:
            found[number] = ("tests", listed(value)) if value else ("none", [])
    return found
