"""Which files of a lean run somebody named: the points, and the builder in shown.md."""
import os
import re

import lean_points
from loop_md import read_text


def shown_files(text):
    """Return the files shown.md names: its `Also:` lines, and the files of the tests under its points."""
    found = set()
    for line in (line.strip() for line in text.lstrip("\ufeff").splitlines()):
        if line.lower().startswith("also:"):
            found.update(lean_points.listed(line[5:]))
        elif re.match(r"P\d+:", line) and not re.match(r"P\d+:\s*(not done|no test)", line):
            for part in line.split(":", 1)[1].split(";"):
                part = re.sub(r"^\s*(changes|removes):", "", part)
                found.update(name.split("::")[0] for name in lean_points.split_tests(part) if "::" in name)
    return {name.replace("\\", "/").removeprefix("./") for name in found} - {""}


def somebody_named(run):
    """Return (the files the points name, those the builder names in shown.md: `Also:` lines and test files)."""
    points, shown = os.path.join(run, "points.md"), os.path.join(run, "shown.md")
    said = lean_points.named_files(read_text(points)) if run and os.path.isfile(points) else set()
    built = shown_files(read_text(shown)) if run and os.path.isfile(shown) else set()
    return said, built
