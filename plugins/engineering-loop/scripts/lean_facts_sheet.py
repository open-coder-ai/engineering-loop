"""Read points.md and shown.md, the two files the lead and the builder write, as data."""
import os
import re

from lean_facts_titles import split
from lean_points_text import first_point
from loop_md import read_text

POINT = re.compile(r"(?m)^(P\d+):[ \t]*(.*)$")


def read_points(run):
    """Return (the request's points [(id, text)], the Files line, the whole text) of points.md."""
    path = os.path.join(run, "points.md")
    text = read_text(path) if os.path.isfile(path) else ""
    lines, files = text.splitlines(), re.findall(r"(?m)^Files:[ \t]*(.*)$", text)
    own = "\n".join(lines[first_point(lines) or 0:])  # the request may hold lines that start with P0: or P1: too
    return list(dict(POINT.findall(own)).items()), files[-1] if files else "", text


MORE = re.compile(r";\s*(changes|removes):")


def listed(value):
    """Return the test names of a comma-separated list."""
    named = [one.partition("::") for one in split(value)]
    return [file.replace("\\", "/") + mark + rest for file, mark, rest in named]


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
