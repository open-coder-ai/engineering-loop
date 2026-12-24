"""What of a request is prose: a closed code fence is left out, and a heading that asks for something is found."""
import re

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
