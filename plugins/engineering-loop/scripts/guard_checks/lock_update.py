"""Say why a lock file that changed alone is more than an update of its packages from the project's own registry."""
import collections
import os
import re

from guard_checks import lock_read
from guard_checks.base import data

# a package manager's own settings, which say where packages come from
SETTINGS = re.compile(r"(?:^|/)(?:\.npmrc|\.yarnrc(?:\.ya?ml)?|\.pnpmfile\.c?js|\.cargo/config(?:\.toml)?|uv\.toml|"
                      r"poetry\.toml|pip\.(?:conf|ini))$")
SHORT = 4  # letters: below this, two honest names are often one letter apart


def near(one, other):
    """Say whether two names differ by one letter: one more, one less, another one, or two neighbours swapped."""
    if one == other or abs(len(one) - len(other)) > 1:
        return False
    if len(one) > len(other):
        one, other = other, one
    at = next((at for at, (a, b) in enumerate(zip(one, other)) if a != b), len(one))
    if len(one) < len(other):
        return one[at:] == other[at + 1:]
    return one[at + 1:] == other[at + 1:] or (
        one[at:at + 2] == other[at:at + 2][::-1] and one[at + 2:] == other[at + 2:])


def number(version):
    """Return a version as numbers that compare."""
    return tuple(int(part) for part in re.match(r"\d+(?:\.\d+)*", version)[0].split("."))


def highest(packages):
    """Return {name: the highest version} of the registry's packages."""
    found = {}
    for one in packages:
        if lock_read.VERSION.match(one.version):
            found[one.name] = max(found.get(one.name, (0,)), number(one.version))
    return found


def registries(old, name):
    """Return the addresses a package of this name may come from: its own, its scope's, else the lock file's. A file
    that named none (the project's settings do) stays without."""
    held = [one for one in old.packages if one.sources]
    scope = name.split("/")[0] if name.startswith("@") else ""
    alike = [one for one in held if one.name.startswith(scope + "/" if scope else "") and (scope or one.name[0] != "@")]
    groups = ([one for one in held if one.name == name], alike, held)
    found = next((group for group in groups if group), [])
    return frozenset().union(*(one.sources for one in found))


def by_kind(sums):
    """Return {algorithm or file: its checksums}: an installer takes any one of several."""
    found = collections.defaultdict(set)
    for key, value in sums:
        found[key].add(value)
    return found


def changed_sums(one, before):
    """Say whether a package lost its checksums, or has others than the same version had."""
    if not before.sums:
        return False
    was, now = by_kind(before.sums), by_kind(one.sums)
    shared = set(was) & set(now)
    more = any(key.startswith("file ") for key in set(now) - set(was))  # one more file of a version that was there
    return not shared or more or any(was[key] != now[key] for key in shared)


def wrong(one, old, versions, names, known):
    """Return why one package of the new lock file is no plain update, or "". `known`: names many projects use, never
    taken for a slip of another; `names`: those and the ones the lock file held."""
    where = one.name
    if one.sources is None:
        return f"{where} comes from a git, tarball or file address, not from a registry"
    if one.real != one.name and not any((each.name, each.real) == (one.name, one.real) for each in old.packages):
        return f"{where} now leads to the package {one.real}"
    if not lock_read.VERSION.match(one.version):
        return f"{where} has no plain version"
    same = [each for each in versions.get((one.name, one.version), ()) if each.sources is not None]
    was = [each for each in old.packages if each.name == one.name and each.sources is not None]
    if any(changed_sums(one, each) for each in same):
        return f"{where} {one.version} has another checksum than before"
    if same and one.needs not in [each.needs for each in same]:
        return f"{where} {one.version} needs other packages than before"
    if not one.sources and any(each.sources for each in was or old.packages) and all(each.sources for each in was):
        return f"{where} has no address"
    if one.sources - registries(old, one.name):
        return f"{where} comes from an address that is not this project's registry for it"
    bare = not one.sums and any(each.sums for each in was or old.packages) and not any(not each.sums for each in was)
    if bare or was and all("sha512" in dict(each.sums) for each in was) and "sha512" not in dict(one.sums):
        return f"{where} has no checksum, or a weaker one than before"
    if one.runs and not any(each.runs for each in was):
        return f"{where} runs a script when it is installed, which it did not before"
    scoped = one.name[0] == "@" and any(name.startswith(one.name.split("/")[0] + "/") for name in names)
    if not was and len(one.name) >= SHORT and one.name not in known and not scoped and (  # a scope has one owner
            slip := next((name for name in sorted(names) if near(one.name, name)), "")):
        return f"the new package {where} is one letter off {slip}"
    return ""


def doubt(file, beside=()):
    """Return (why this change is no plain update, or ""; the names of the packages it brings). `beside`: every path
    of the change."""
    if moved := next((path for path in beside if SETTINGS.search(path)), ""):
        return f"{moved}, which can name another registry, changed with it", []
    if file.kind != "modified" or file.old is None or file.new is None:
        return "it is new, moved or not read", []
    old, new = (lock_read.read(os.path.basename(file.path), text) for text in (file.old, file.new))
    if old is None or new is None:
        return "its form is not one this rule can check", []
    if old.rest != new.rest or not old.packages or not new.packages:
        return "more than its packages changed", []
    versions = collections.defaultdict(list)
    for one in old.packages:
        versions[(one.name, one.version)].append(one)
    held, before = {one.name for one in old.packages}, set(old.packages)
    known = set(data("known_packages.json")[old.kind])
    names = held | old.roots | known
    needed = new.roots.union(*(one.needs for one in new.packages))
    fresh = sorted({one.name for one in new.packages} - held)
    sums = collections.defaultdict(dict)
    for one in new.packages:
        if one not in before and (why := wrong(one, old, versions, names, known)):
            return why, fresh
        for key, value in one.sums:
            if sums[(one.name, one.version)].setdefault(key, value) != value and one not in before:
                return f"{one.name} {one.version} has two checksums", fresh
    if loose := [name for name in fresh if name not in needed]:
        return f"nothing in it needs the new package {loose[0]}", fresh
    gone = held - {one.name for one in new.packages}
    if not new.roots:  # the file does not say what the project needs: what no other package needed was that
        needed = needed | (gone - set().union(*(one.needs for one in old.packages)))
    if lost := sorted(gone & needed):
        return f"{lost[0]} is still needed and gone from it", fresh
    was, now = highest(old.packages), highest(new.packages)
    back = {one.name for one in new.packages if (one.name, one.version) not in versions}  # not one that only stays
    if older := sorted(name for name in back & set(was) & set(now) if now[name] < was[name]):
        return f"{older[0]} goes back to an older version", fresh
    return "", fresh
