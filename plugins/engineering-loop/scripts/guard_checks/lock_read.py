"""Read a lock file into its packages by place: each one's version, address, checksums and needs; and all the rest."""
import collections
import json
import re
from typing import NamedTuple, Optional
from urllib.parse import urlsplit

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

MODULES = "node_modules/"
NPM_NEEDS = ("dependencies", "optionalDependencies", "peerDependencies")
NPM_FREE = {"engines", "funding", "license"}  # said of a package, and used by no installer to choose or to run
TREE = {"version", "resolved", "integrity", "requires", "dependencies", "dev", "optional", "devOptional", "peer",
        "bundled"}
NPM_NAME = r"(?:@[A-Za-z0-9][\w.~-]*/)?[A-Za-z0-9][\w.~-]*"
NPM_PLACE = re.compile(rf"(?:{MODULES}{NPM_NAME})(?:/{MODULES}{NPM_NAME})*\Z", re.ASCII)
NAME = re.compile(r"[A-Za-z0-9][\w.-]*\Z", re.ASCII)
FILE_URL = re.compile(r"https://[A-Za-z0-9.:-]+(?:/[\w.+~-]+)+\Z", re.ASCII)
SDIST = re.compile(r"(.+)-([^-]+)\.(?:tar\.gz|zip|tar\.bz2)\Z")
WHEEL = re.compile(r"([^-]+)-([^-]+)(?:-\d[^-]*)?-[^-]+-[^-]+-[^-]+\.whl\Z")
CARGO_KEYS = {"name", "version", "source", "checksum", "dependencies"}
POETRY_KEYS = {"name", "version", "description", "category", "optional", "python-versions", "groups", "markers",
               "files", "develop", "dependencies", "extras", "source"}
UV_KEYS = {"name", "version", "source", "sdist", "wheels", "dependencies", "optional-dependencies",
           "resolution-markers"}


class Unread(Exception):
    """The text is not a lock file of a form that is read here."""


class Package(NamedTuple):
    """One package entry at its place."""

    name: str
    version: str
    sources: Optional[frozenset]  # the registry addresses it comes from, empty when it says none; None: another address
    sums: tuple  # (algorithm, checksum) pairs
    files: tuple  # the names of its files, of a Python package
    needs: tuple  # (name, version or "") pairs
    other: str  # every other field that counts, as text
    whole: str  # the entry as it stands


class Lock(NamedTuple):
    """A lock file: its packages by place, the project's own packages with their needs, and everything else."""

    kind: str
    packages: dict
    own: dict
    rest: str
    named: dict  # name -> the places of its packages
    ours: frozenset  # the names of the project's own and linked packages
    links: frozenset  # npm's places that lead to a folder of the project


def lock(kind, packages, own, rest, ours, links=()):
    """Return a Lock with its index by name, made this once."""
    named = {}
    for place, one in packages.items():
        named.setdefault(one.name, []).append(place)
    return Lock(kind, packages, own, rest, named, frozenset(ours), frozenset(links))


def text_in(value, kind=str):
    """Return a value of this type, else refuse the file."""
    if not isinstance(value, kind):
        raise Unread
    return value


def once(pairs):
    """Return an object of a JSON text; a key that stands twice is refused, as readers differ on which one counts."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise Unread
    return dict(pairs)


def plain(value):
    """Return a value as text that is the same for the same value."""
    return json.dumps(value, sort_keys=True, default=str)


def npm_needs(entry, own=False):
    """Return the needs of an npm entry; a project's own package has those of its development too."""
    names = set()
    for key in (*NPM_NEEDS, *(("devDependencies",) if own else ())):
        names.update(text_in(entry.get(key, {}), dict))
    return tuple(sorted((name, "") for name in names))


def npm_package(place, entry):
    """Return the package of an npm place."""
    name, version = place.rsplit(MODULES, 1)[1], text_in(entry["version"])
    sources = frozenset()
    if "resolved" in entry:
        address, end = text_in(entry["resolved"]), f"{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
        sources = frozenset((address[:-len(end)],)) if address.endswith("/" + end) else None
    sums = tuple(tuple(one.split("-", 1)) for one in text_in(entry.get("integrity", "")).split())
    if any(len(one) != 2 or "?" in one[1] for one in sums):  # an option after ? is no part of a checksum
        raise Unread
    known = {"version", "resolved", "integrity", *NPM_NEEDS, *NPM_FREE}
    other = {key: value for key, value in entry.items() if key not in known}
    return Package(name, version, sources, sums, (), npm_needs(entry), plain(other), plain(entry))


def tree_places(tree, above=""):
    """Return {place: entry} of the older half of a version 2 file."""
    found = {}
    for name, entry in text_in(tree, dict).items():
        place = above + MODULES + name
        if set(text_in(entry, dict)) - TREE:
            raise Unread
        found[place] = entry
        found.update(tree_places(entry.get("dependencies", {}), place + "/"))
    return found


def npm(text):
    """Read package-lock.json or npm-shrinkwrap.json of form 2 or 3."""
    held = json.loads(text, object_pairs_hook=once)
    if text_in(held, dict).get("lockfileVersion") not in (2, 3):
        raise Unread
    entries, tree = text_in(held.pop("packages"), dict), held.pop("dependencies", {})
    packages, own, rest = {}, {}, {}
    for place, entry in entries.items():
        if NPM_PLACE.match(place) and not text_in(entry, dict).get("link"):
            packages[place] = npm_package(place, entry)
        elif MODULES in place and not entry.get("link"):
            folder = place[:place.index(MODULES)].rstrip("/")
            if folder not in entries or not NPM_PLACE.match(place[place.index(MODULES):]):
                raise Unread
            packages[place] = npm_package(place, entry)
        else:
            rest[place] = entry
            own[place] = npm_needs(entry, own=True)
    for place, entry in tree_places(tree).items():  # what an old npm reads says the same as what a new one reads
        beside = entries.get(place, {})
        if place in packages and any(entry.get(key) != beside.get(key) for key in ("version", "resolved", "integrity")):
            raise Unread
        if place not in packages and not beside.get("link"):
            raise Unread
    links = {place: entry for place, entry in tree_places(tree).items() if place not in packages}
    ours = {place.rsplit(MODULES, 1)[-1] for place in rest} | {place.rsplit("/", 1)[-1] for place in rest}
    ours |= {str(entry["name"]) for entry in rest.values() if "name" in entry}
    return lock("npm", packages, own, plain([held, rest, links, bool(tree)]), ours,
                [place for place, entry in rest.items() if entry.get("link")])


def tables(text, keys):
    """Return (the [[package]] tables of a TOML lock file, everything else); a field not among these is refused."""
    if tomllib is None:
        raise Unread
    held = tomllib.loads(text)
    packages = text_in(held.pop("package"), list)
    for entry in packages:
        if not NAME.match(text_in(entry, dict)["name"]) or set(entry) - keys:
            raise Unread
    return packages, held


def cargo_class(version):
    """Return the part of a version within which Cargo holds one copy: the major, or the first that is not zero."""
    parts = version.split("+")[0].split("-")[0].split(".")
    at = next((at for at, part in enumerate(parts) if part != "0"), len(parts) - 1)
    return ".".join(parts[:at + 1])


def cargo(text):
    """Read Cargo.lock; a package with no source is the project's own."""
    entries, rest = tables(text, CARGO_KEYS)
    packages, own, locals_ = {}, {}, []
    for entry in entries:
        name, version = entry["name"], text_in(entry["version"])
        needs = tuple((one.split(" ") + [""])[:2] for one in text_in(entry.get("dependencies", []), list))
        needs = tuple(sorted((need, wanted) for need, wanted in needs))
        if "source" not in entry:
            place = f"{name} {version}"
            if place in own:
                raise Unread
            own[place] = needs
            locals_.append([place, [need for need, _ in needs]])
            continue
        source, place = text_in(entry["source"]), f"{name} {cargo_class(version)}"
        if place in packages:
            raise Unread
        sources = frozenset((source,)) if source.startswith(("registry+", "sparse+")) else None
        sums = (("sha256", text_in(entry["checksum"])),) if "checksum" in entry else ()
        packages[place] = Package(name, version, sources, sums, (), needs, "", plain(entry))
    return lock("cargo", packages, own, plain([rest, sorted(locals_)]), [place.split(" ")[0] for place in own])


def flat(name):
    """Return a Python package's name in the one spelling names are compared in."""
    return re.sub(r"[-_.]+", "-", name).lower()


def summed(text):
    """Return a file's checksum as (algorithm, checksum)."""
    name, _, value = text_in(text).partition(":")
    return name, value


def by_name(entries, packages):
    """Return packages by place: the name, with the version where a name stands more than once."""
    names, found = collections.Counter(flat(entry["name"]) for entry in entries), {}
    for entry, package in zip(entries, packages):
        place = flat(entry["name"]) + (f" {entry['version']}" if names[flat(entry["name"])] > 1 else "")
        if place in found:
            raise Unread
        found[place] = package
    return found


def poetry(text):
    """Read poetry.lock; a package with no source comes from PyPI."""
    entries, rest = tables(text, POETRY_KEYS)
    packages = []
    for entry in entries:
        source = text_in(entry.get("source", {}), dict)
        address = frozenset((plain(source),)) if source.get("type", "legacy") == "legacy" else None
        files = [(text_in(one["file"]), summed(one["hash"])) for one in entry["files"] if set(one) == {"file", "hash"}]
        if len(files) != len(entry["files"]):
            raise Unread
        other = {key: entry.get(key) for key in ("category", "optional", "groups", "markers", "develop")}
        packages.append(Package(
            flat(entry["name"]), text_in(entry["version"]), address,
            tuple(mark for _, mark in files), tuple(name for name, _ in files),
            tuple(sorted((flat(name), "") for name in text_in(entry.get("dependencies", {}), dict))),
            plain(other), plain(entry)))
    return lock("python", by_name(entries, packages), {}, plain(rest), ())


def uv(text):
    """Read uv.lock: a registry's package has that address, and the hosts of its files."""
    whole = tables(text, UV_KEYS | {"dev-dependencies", "metadata"})
    entries, packages, own, ours = [], [], {}, []
    for entry in whole[0]:
        source = text_in(entry["source"], dict)
        local = bool(set(source) & {"virtual", "editable", "directory", "path"})
        parts = [entry.get("dependencies", []), *entry.get("optional-dependencies", {}).values(),
                 *(entry.get("dev-dependencies", {}).values() if local else ())]
        needs = tuple(sorted({(flat(one["name"]), one.get("version", "")) for part in parts for one in part}))
        if local:
            own[plain(entry)] = needs
            ours.append(flat(entry["name"]))
            continue
        files = [*([entry["sdist"]] if "sdist" in entry else []), *entry.get("wheels", [])]
        if set(entry) - UV_KEYS or any(set(one) - {"url", "hash", "size", "upload-time"} for one in files):
            raise Unread
        registry = set(source) == {"registry"} and all(
            FILE_URL.match(one["url"]) and "/." not in one["url"] for one in files)
        address = frozenset((source["registry"], *(urlsplit(one["url"]).netloc for one in files))) if registry else None
        entries.append(entry)
        packages.append(Package(
            flat(entry["name"]), text_in(entry["version"]), address, tuple(summed(one["hash"]) for one in files),
            tuple(one["url"].rsplit("/", 1)[-1] for one in files), needs,
            plain({"resolution-markers": entry.get("resolution-markers")}), plain(entry)))
    return lock("python", by_name(entries, packages), own, plain([whole[1], sorted(own)]), ours)


READERS = {"package-lock.json": npm, "npm-shrinkwrap.json": npm, "Cargo.lock": cargo, "poetry.lock": poetry,
           "uv.lock": uv}


def read(name, text):
    """Return the Lock of a lock file's text; any error says that it is of no form read here."""
    return READERS[name](text)
