"""Compare versions as npm, Cargo and Python do, prereleases included, and hold a file's name against its package."""
import re

from guard_checks.lock_read import SDIST, WHEEL, flat

SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?\Z", re.ASCII)
PYTHON = re.compile(r"(?:(\d+)!)?(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?(?:\.post(\d+))?(?:\.dev(\d+))?\Z", re.ASCII)
LAST = float("inf")


def order(kind, version):
    """Return a version as a value that compares, or None when it is not written as its registry writes them."""
    if kind != "python":
        found = SEMVER.match(version)
        if not found:
            return None
        marks = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in (found[4] or "").split("."))
        return tuple(map(int, found.group(1, 2, 3))), not found[4], marks
    found = PYTHON.match(version)
    if not found:
        return None
    release = [int(part) for part in found[2].split(".")]
    while len(release) > 1 and not release[-1]:
        release.pop()
    pre = (found[3], int(found[4])) if found[3] else ("", 0) if found[6] and not found[5] else ("z", 0)
    post, dev = int(found[5]) if found[5] else -1, int(found[6]) if found[6] else LAST
    return int(found[1] or 0), tuple(release), pre, post, dev


def marked(kind, version):
    """Say whether a version is a prerelease."""
    if kind != "python":
        return "-" in version.split("+")[0]
    found = PYTHON.match(version)
    return bool(found and (found[3] or found[6]))


def file_fits(file, name, version):
    """Say whether a wheel's or a source archive's name is this package's in this version."""
    found = WHEEL.match(file) or SDIST.match(file)
    return bool(found) and flat(found[1]) == name and order("python", found[2]) == order("python", version)
