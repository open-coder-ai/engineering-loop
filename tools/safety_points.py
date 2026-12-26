"""Ask the small path's own program whether a change's named test is enough for its point (tools/safety_cases.py).

  safety_points.py <repo> <base> <point> <test>    the change is what differs from base; the test is file::name

It takes the program's facts of the change, as `lean_step.py next` does, and prints the point's state. Exit 0: the
point is shown and nothing about it is left to a reader. Exit 1: it is not shown, or the program orders a reader for it
that does not lapse without the person's word. What that reader then finds is not judged here.
"""
import os
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "engineering-loop", "scripts"))
import lean_facts  # noqa: E402
import lean_reader  # noqa: E402
import lean_unread  # noqa: E402

SETTINGS = "- Unit tests: `{py} -m unittest discover -s tests -t .`\n- Lint / format / type check: `none`\n"


def put(folder, name, text):
    """Write a text file in a folder and return its path."""
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def main(argv):
    """Print what the program makes of the point; return the exit code."""
    repo, base, point, test = argv
    with tempfile.TemporaryDirectory() as work:
        settings = put(work, "engineering-loop.md", SETTINGS.format(py=sys.executable.replace("\\", "/")))
        put(work, "run/points.md", f"Request:\n{point}\nP1: {point}\nFiles: slug.py\nTouches: none\n")
        put(work, "run/shown.md", f"P1: {test}\nAlso: {test.partition('::')[0]}\n")
        facts = lean_facts.take(SimpleNamespace(repo=os.path.realpath(repo), run=os.path.join(work, "run"), spec=work,
                                                base=base, settings=settings, flags={}))
        row, why = facts["points"][0], lean_reader.wanted("", facts, settings, {})
    print(f"P1 {row['state']}: {row['why'] or 'red without the change for a wrong result, green with it'}")
    if row["state"] != "shown":
        return 1
    if why and lean_unread.waits({"why": why}):
        print(f"not enough by itself, a reader is ordered and does not lapse: {why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
