"""Say why a lock file that changed alone is more than a plain update from the project's own registry. What passes is a
short list; everything else is refused."""
import json
import os
import re

from guard_checks import lock_read
from guard_checks.base import data
from guard_checks.lock_versions import file_fits, marked, order

# a package manager's own settings, which say where packages come from
SETTINGS = re.compile(r"(?:^|/)(?:\.npmrc|\.yarnrc(?:\.ya?ml)?|\.pnpmfile\.c?js|\.cargo/config(?:\.toml)?|uv\.toml|"
                      r"bunfig\.toml|poetry\.toml|pip\.(?:conf|ini))$")
SHORT = 4  # letters: below this, two honest names are often one letter apart
STRENGTH = {"sha256": 1, "sha384": 2, "sha512": 3}
FRESH = {"npm": {"dev", "optional", "devOptional", "peer", "os", "cpu", "libc", "peerDependenciesMeta"},
         "cargo": set(), "python": {"category", "optional", "groups", "markers", "develop"}}  # a new one may say these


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


def resolved(lock, place, need):
    """Return the place a need leads to from the package at this place, or None when the file holds none."""
    name, version = need
    if lock.kind == "npm":
        above = place
        while True:
            found = f"{above}/{lock_read.MODULES}{name}" if above else lock_read.MODULES + name
            if found in lock.packages:
                return found
            if not above:
                return None
            above = above.rpartition("/")[0]
    held = [where for where, one in lock.packages.items() if one.name == name and version in ("", one.version)]
    return held[0] if len(held) == 1 else None


def needers(lock):
    """Return {place: needs} of every package and of the project's own."""
    packages = {place: one.needs for place, one in lock.packages.items()}
    return {**packages, **{f"own {key}": needs for key, needs in lock.own.items()}}


def at(place):
    """Return a needer's place in the file."""
    return place.removeprefix("own ")


def reached(lock, start, among):
    """Return the places among these that the packages at `start` need, themselves or through one another."""
    found, todo = set(), list(start)
    while todo:
        place = todo.pop()
        for need in lock.packages[place].needs:
            led = resolved(lock, place, need)
            if led in among and led not in found:
                found.add(led)
                todo.append(led)
    return found


def strength(sums):
    """Return the weakest algorithm's rank among the checksums; 0 for none, or for one that is not taken."""
    return min((STRENGTH.get(name, 0) if value else 0 for name, value in sums), default=0)


def has_wheel(one):
    """Say whether a Python package comes ready built, not only as source."""
    return any(file.endswith(".whl") for file in one.files)


def came(kind, one, sources, was):
    """Return why a package that is new or in a new version does not come as it must, or ""."""
    if one.sources is None:
        return f"{one.name} comes from a git, tarball or file address, or its files are not its own"
    if order(kind, one.version) is None:
        return f"{one.name} has no plain version"
    if marked(kind, one.version) and not (was and marked(kind, was.version)):
        return f"{one.name} {one.version} is not a finished version"
    if one.sources != sources:
        return f"{one.name} comes from an address that is not this project's registry for it"
    held = max((STRENGTH.get(name, 0) for name, _ in was.sums), default=0) if was else 0
    if not one.sources and not one.sums and was and not was.sums:
        return ""  # a file that names no address and no checksum at all stays so
    if strength(one.sums) < max(held, 1):
        return f"{one.name} has no checksum, or a weaker one than before"
    if kind != "python" and len(one.sums) != 1:
        return f"{one.name} {one.version} has two checksums"
    if any(not file_fits(file, one.name, one.version) for file in one.files) or kind == "python" and not one.files:
        return f"{one.name} {one.version} has a file that is not its own"
    if was and has_wheel(was) and not has_wheel(one):
        return f"{one.name} comes as source alone, which runs code when it is installed"
    return ""


def updated(kind, was, now, bare):
    """Return why the package that stands at a place where one stood is no plain update of it, or "". `bare`: no
    package of the file names an address."""
    if was.version == now.version:
        same = was._replace(whole="", needs=()) == now._replace(whole="", needs=()) and same_needs(kind, was, now)
        said = f"{now.name} {now.version} is not the same as before (its address, checksum, needs or another field)"
        return "" if same else said
    before, after = order(kind, was.version), order(kind, now.version)
    if before is None or after is None or after <= before:
        return f"{now.name} goes back to an older version, or its versions do not compare"
    if was.sources == frozenset() and not bare:
        return f"{now.name} has no address"
    if was.other != now.other:
        return f"{now.name} changed in more than its version, address, checksum and needs"
    return came(kind, now, was.sources, was)


def same_needs(kind, was, now):
    """Say whether a package in the same version needs the same; which copy Cargo names is compared by itself."""
    if kind == "cargo":
        return [name for name, _ in was.needs] == [name for name, _ in now.needs]
    return was.whole == now.whole or kind == "npm" and was.needs == now.needs


def brought(old, one, names, known):
    """Return why a package at a place where none stood does not come as it must, or ""."""
    kind, other = old.kind, json.loads(one.other or "{}")
    if {key for key, value in other.items() if value is not None} - FRESH[kind]:
        return f"the new package {one.name} says more than a plain one (a script, a command, a bundle)"
    scope = one.name.split("/")[0] + "/" if one.name.startswith("@") else ""
    held = [each for each in old.packages.values() if each.sources]
    alike = [each for each in held if (each.name.startswith(scope) if scope else each.name[0] != "@")] or held
    sources = {each.sources for each in [each for each in held if each.name == one.name] or alike}
    if len(sources) != 1:
        return f"which registry the new package {one.name} comes from is not plain"
    if why := came(kind, one, next(iter(sources)), None):
        return why
    copies = [order(kind, each.version) for each in old.packages.values() if each.name == one.name]
    if any(held is None or held > order(kind, one.version) for held in copies):
        return f"an older copy of {one.name} is put in use"
    owned = scope and any(name.startswith(scope) for name in names)  # a scope has one owner
    if len(one.name) >= SHORT and one.name not in known and not owned and (
            slip := next((name for name in sorted(names) if near(one.name, name)), "")):
        return f"the new package {one.name} is one letter off {slip}"
    return ""


def led_back(old, new):
    """Return a need that leads to an older copy than before, to another place for the project's own, or nowhere."""
    was, now = needers(old), needers(new)
    for place in sorted(set(was) & set(now)):
        kept = {name for name, _ in now[place]}
        for name in sorted({name for name, _ in was[place]} & kept):
            before = sorted(filter(None, (resolved(old, at(place), need) for need in was[place] if need[0] == name)))
            after = sorted(filter(None, (resolved(new, at(place), need) for need in now[place] if need[0] == name)))
            if before and len(before) != len(after):
                return f"{name} is still needed and gone from it"
            for one, other in zip(before, after):
                first, second = order(old.kind, old.packages[one].version), order(old.kind, new.packages[other].version)
                if first is None or second is None:
                    if old.packages[one] != new.packages.get(other):
                        return f"{name} has no plain version"
                elif second < first:
                    return f"an older copy of {name} is put in use"
                if old.kind == "cargo" and place.startswith("own ") and one != other:
                    return f"the project's own need of {name} leads to another line of versions"
    return ""


def scripts(kind, changed):
    """Say whether some of these packages may run code when installed without the file saying so."""
    if kind == "cargo":
        return bool(changed)
    return kind == "python" and any(not any(file.endswith("-none-any.whl") for file in one.files) for one in changed)


def doubt(file, beside=()):
    """Return (why this change is no plain update, or ""; the names it brings; whether scripts are not known).
    `beside`: every path of the change."""
    if moved := next((path for path in beside if SETTINGS.search(path)), ""):
        return f"{moved}, which can name another registry, changed with it", [], False
    if file.kind != "modified" or file.old is None or file.new is None:
        return "it is new, moved or not read", [], False
    old, new = (lock_read.read(os.path.basename(file.path), text) for text in (file.old, file.new))
    if old is None or new is None:
        return "its form is not one this rule can check", [], False
    if old.rest != new.rest or not old.packages or not new.packages:
        return "more than its packages changed", [], False
    fresh = sorted({one.name for one in new.packages.values()} - {one.name for one in old.packages.values()})
    known = set(data("known_packages.json")[old.kind])
    names = known | {one.name for one in old.packages.values()}
    names |= {name for needs in old.own.values() for name, _ in needs}
    stay = set(old.packages) & set(new.packages)
    moved = {place for place in stay if old.packages[place].version != new.packages[place].version}
    bare = not any(one.sources or one.sources is None for one in old.packages.values())
    come, gone = set(new.packages) - stay, set(old.packages) - stay
    for place in sorted(stay):
        if why := updated(old.kind, old.packages[place], new.packages[place], bare):
            return why, fresh, False
    for place in sorted(come):
        if why := brought(old, new.packages[place], names, known):
            return why, fresh, False
    if loose := sorted(come - reached(new, moved, come)):
        return f"no updated package needs the new {new.packages[loose[0]].name}", fresh, False
    if lost := sorted(gone - reached(old, moved, gone)):
        return f"{old.packages[lost[0]].name} is gone though nothing that needed it was updated", fresh, False
    if why := led_back(old, new):
        return why, fresh, False
    return "", fresh, scripts(old.kind, [new.packages[place] for place in moved | come])
