"""What of points.md is the person's: where the request ends, and what of it is prose, headings that ask among it."""
import re

NUMBERED = re.compile(r"P(\d+):")

# the headings an issue or its template brings by itself; English only, and any other heading of words asks
SECTION = re.compile(
    r"(?i)^(?:description|context|background|summary|overview|details?|notes?|motivation|proposal|problem|solution"
    r"|goals?|scope|out of scope|non-goals?|requirements?|acceptance criteria|steps(?: to reproduce)?|expected"
    r"(?: behaviou?r| result)?|actual(?: behaviou?r| result)?|current behaviou?r|environment|screenshots?|logs?"
    r"|additional (?:context|information|notes)|how to (?:test|reproduce)|reproduction|tasks?|to ?do|checklist"
    r"|alternatives(?: considered)?|describe .*|is your feature request .*|what (?:happened|happens|happens now"
    r"|did you (?:do|expect|see)|you expected|should happen|is (?:expected|the problem)))\W*$")


def prose(text):
    """Return the lines of a text with every closed code fence blanked; a fence that never closes is no fence."""
    lines, at = list(text.splitlines()), 0
    while at < len(lines):
        opening = lines[at].lstrip()[:3]
        if opening in ("```", "~~~"):
            end = next((n for n in range(at + 1, len(lines)) if lines[n].lstrip().startswith(opening)), at)
            lines[at:end + 1] = [""] * (end + 1 - at)
            at = end
        at += 1
    return lines


def headings(text):
    """Return (line number, words) of every heading that is not a section's stock name."""
    found = []
    for number, line in enumerate(prose(text)):
        bare = line.strip()
        said = bare.strip("#").strip()
        if bare.startswith("#") and said and not SECTION.match(said):
            found.append((number, said))
    return found


def first_point(lines):
    """Return the index of the run's first point, or None: the last `P1:` of the lines right before the last `Files:`.
    What stands above it is the request, whose own lines may start with P0: and P1:, the usual names of priorities."""
    end = max((at for at, line in enumerate(lines) if line.startswith("Files:")), default=len(lines))
    first = end
    while first > 1 and (NUMBERED.match(lines[first - 1]) or lines[first - 1].startswith("Background:")
                         or not lines[first - 1].strip()):
        first -= 1
    numbered = [at for at in range(first, end) if NUMBERED.match(lines[at])]
    return next((at for at in reversed(numbered) if lines[at].startswith("P1:")), numbered[0] if numbered else None)


def request_part(text):
    """Return what stands under `Request:` in points.md, or ""."""
    lines = text.lstrip("\ufeff").splitlines()
    start = next((at for at, line in enumerate(lines) if line.startswith("Request:")), None)
    if start is None:
        return ""
    first = first_point(lines)
    return "\n".join([lines[start][8:], *lines[start + 1:first if first is not None else len(lines)]]).strip()


ASSUMED = re.compile(r"(?i)^Assumed:\s*(.*)$")


def assumed_by_builder(text):
    """Return what the builder says it settled by itself, one a line of shown.md; `none` is nothing."""
    found = [match.group(1).strip() for line in text.splitlines() if (match := ASSUMED.match(line.strip()))]
    return [one for one in found if one and one.lower().rstrip(".") != "none"]
