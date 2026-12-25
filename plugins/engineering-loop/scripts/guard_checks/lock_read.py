"""Read a lock file into its packages: each one's address, checksums, install script and needs; and all the rest."""
import json
import re
from typing import NamedTuple, Optional
from urllib.parse import urlsplit

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

DEFAULTS = {"npm": {"https://registry.npmjs.org/", "https://registry.yarnpkg.com/"},
            "cargo": {"registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/"},
            "python": {"pypi", "https://pypi.org/simple", "https://files.pythonhosted.org"}}
VERSION = re.compile(r"\d+(\.\d+)*([-+.]?[A-Za-z0-9][\w.+-]*)?\Z")
MODULES = "node_modules/"
NEEDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


class Unread(Exception):
    """The text is not a lock file of a form that is read here."""


class Package(NamedTuple):
    """One package entry."""

    name: str
    real: str  # the package the entry leads to: another name only for an alias
    version: str
    sources: Optional[frozenset]  # the registry addresses it comes from; None: a git, tarball or file address
    sums: tuple  # (algorithm or file name, checksum) pairs
    runs: bool  # it says that it has an install script
    needs: frozenset


class Lock(NamedTuple):
    """A lock file: its packages, what the project itself needs, and everything else, which no update changes."""

    kind: str
    packages: tuple
    roots: frozenset
    rest: str


def text_in(value, kind=str):
    """Return a value when it has this type (None passes), else refuse the file."""
    if value is not None and not isinstance(value, kind):
        raise Unread
    return value


def once(pairs):
    """Return an object of a JSON text; a key that stands twice is refused, as readers differ on which one counts."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise Unread
    return dict(pairs)


def tarball(address, real, version):
    """Return the registry an npm tarball's address stands under, when it is this package's in this version."""
    end = f"{real}/-/{real.rsplit('/', 1)[-1]}-{version}.tgz"
    return frozenset((address[:-len(end)],)) if address.endswith("/" + end) else None


def npm_sums(integrity):
    """Return the checksums of an integrity text."""
    return tuple(tuple(one.split("-", 1)) for one in (integrity or "").split() if "-" in one)


def npm_package(name, entry, needs):
    """Return a package of an npm lock entry; a version that is an address makes it no registry's."""
    real, version = text_in(entry.get("name")) or name, text_in(entry.get("version")) or ""
    address = text_in(entry.get("resolved"))
    sources = frozenset() if not address else tarball(address, real, version)
    if entry.get("link") or not VERSION.match(version):
        sources = None
    return Package(name, real, version, sources, npm_sums(text_in(entry.get("integrity"))),
                   bool(entry.get("hasInstallScript")), frozenset(needs))


def npm_tree(tree, found):
    """Add the packages of the nested form (lockfileVersion 1, and the older half of 2)."""
    for name, entry in text_in(tree, dict).items():
        text_in(entry, dict)
        found.append(npm_package(name, {key: value for key, value in entry.items() if key != "name"},
                                 text_in(entry.get("requires") or {}, dict)))
        npm_tree(entry.get("dependencies") or {}, found)


def npm(text):
    """Read package-lock.json or npm-shrinkwrap.json, all three forms."""
    held = json.loads(text, object_pairs_hook=once)
    text_in(held, dict)
    found, own, roots = [], {}, set()
    npm_tree(held.pop("dependencies", None) or {}, found)
    for place, entry in text_in(held.pop("packages", None) or {}, dict).items():
        text_in(entry, dict)
        parts = {key: set(text_in(entry.get(key) or {}, dict)) for key in NEEDS}
        if MODULES in place and not entry.get("link"):
            name = place.rsplit(MODULES, 1)[1]
            found.append(npm_package(name, entry, set().union(*parts.values()) - parts["devDependencies"]))
            continue
        own[place] = entry
        roots.update(*parts.values())
    return Lock("npm", tuple(found), frozenset(roots), json.dumps([held, own], sort_keys=True))


def yarn_names(line):
    """Return {(name, the package it leads to)} of the patterns that head an entry of yarn.lock."""
    names = set()
    for pattern in line[:-1].split(", "):
        pattern = pattern.strip('"')
        name, _, wanted = pattern[1:].partition("@")
        name = pattern[:1] + name
        real = wanted[4:] if wanted.startswith("npm:") else name
        names.add((name, real[:1] + real[1:].partition("@")[0]))
    return names


def yarn(text):
    """Read yarn.lock as yarn 1 writes it, line by line; an unknown line is refused."""
    if "# yarn lockfile v1\n" not in text:
        raise Unread
    entries, entry, needs = [], None, False
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if not line.startswith(" ") and line.endswith(":"):
            entry, needs = {"needs": set(), "names": yarn_names(line)}, False
            entries.append(entry)
        elif entry is not None and re.fullmatch(r"  (dependencies|optionalDependencies):", line):
            needs = True
        elif entry is not None and needs and (found := re.fullmatch(r'    "?([^"\s]+)"? \S.*', line)):
            entry["needs"].add(found[1])
        elif entry is not None and (found := re.fullmatch(r'  (version|resolved|integrity) "?([^"]+)"?', line)):
            if found[1] in entry:
                raise Unread
            entry[found[1]] = found[2]
        else:
            raise Unread
    packages = []
    for entry in entries:
        if len(entry["names"]) != 1:
            raise Unread
        (name, real), = entry["names"]
        address, _, mark = entry.get("resolved", "").partition("#")
        held = npm_package(name, {**entry, "name": real, "resolved": address}, entry["needs"])
        packages.append(held._replace(sums=(*held.sums, *([("sha1#", mark)] if mark else []))))
    return Lock("npm", tuple(packages), frozenset(), "")


def tables(text, keys):
    """Return (the [[package]] tables of a TOML lock file, everything else); a key not among these is refused."""
    if tomllib is None:
        raise Unread
    held = tomllib.loads(text)
    packages = text_in(held.pop("package", None) or [], list)
    for entry in packages:
        if not isinstance(text_in(entry, dict)["name"], str) or set(entry) - keys:
            raise Unread
        text_in(entry.get("version"))
    return packages, held


def own_package(entry, needs):
    """Return what is kept of a package that is the project's own: no update of others changes it."""
    return [entry["name"], entry.get("version"), sorted(needs), repr(entry.get("source"))]


def lock_of(kind, packages, own, rest):
    """Return a Lock of a TOML file; `own`: the rows of own_package."""
    return Lock(kind, tuple(packages), frozenset(name for row in own for name in row[2]), repr((sorted(own), rest)))


def cargo(text):
    """Read Cargo.lock; a package with no source is the project's own."""
    entries, rest = tables(text, {"name", "version", "source", "checksum", "dependencies"})
    packages, own = [], []
    for entry in entries:
        needs = frozenset(str(one).split(" ")[0] for one in text_in(entry.get("dependencies") or [], list))
        source, mark = text_in(entry.get("source")), text_in(entry.get("checksum"))
        if source is None:
            own.append(own_package(entry, needs))
            continue
        sources = frozenset((source,)) if source.startswith(("registry+", "sparse+")) else None
        packages.append(Package(entry["name"], entry["name"], entry.get("version", ""), sources,
                                (("sha256", mark),) if mark else (), False, needs))
    return lock_of("cargo", packages, own, rest)


def poetry(text):
    """Read poetry.lock; a package with no source comes from PyPI."""
    entries, rest = tables(text, {"name", "version", "description", "category", "optional", "python-versions", "groups",
                                  "markers", "marker", "files", "develop", "dependencies", "extras", "source"})
    packages = []
    for entry in entries:
        source = text_in(entry.get("source"), dict)
        sources = frozenset(("pypi",)) if source is None else (
            frozenset((str(source.get("url")),)) if source.get("type") == "legacy" else None)
        files = tuple((f"file {one['file']}", str(one["hash"])) for one in text_in(entry.get("files") or [], list))
        packages.append(Package(entry["name"], entry["name"], entry.get("version", ""), sources, files, False,
                                frozenset(text_in(entry.get("dependencies") or {}, dict))))
    return lock_of("python", packages, [], rest)


def uv(text):
    """Read uv.lock: a registry's package has that address, and the hosts of its files."""
    entries, rest = tables(text, {"name", "version", "source", "sdist", "wheels", "dependencies",
                                  "optional-dependencies", "dev-dependencies", "metadata", "resolution-markers"})
    packages, own = [], []
    for entry in entries:
        extra = [one for part in (entry.get("optional-dependencies") or {}).values() for one in part]
        needs = frozenset(one["name"] for one in [*(entry.get("dependencies") or []), *extra])
        source = text_in(entry.get("source"), dict) or {}
        if set(source) & {"virtual", "editable", "directory", "path"}:
            more = [one["name"] for part in (entry.get("dev-dependencies") or {}).values() for one in part]
            own.append(own_package(entry, needs.union(more)))
            continue
        files = [*([entry["sdist"]] if "sdist" in entry else []), *(entry.get("wheels") or [])]
        hosts = {"{0.scheme}://{0.netloc}".format(urlsplit(one["url"])) for one in files}
        sources = frozenset((source["registry"], *hosts)) if set(source) == {"registry"} else None
        sums = tuple((f"file {one['url'].rsplit('/', 1)[-1]}", str(one["hash"])) for one in files)
        packages.append(Package(entry["name"], entry["name"], entry.get("version", ""), sources, sums, False, needs))
    return lock_of("python", packages, own, rest)


READERS = {"package-lock.json": npm, "npm-shrinkwrap.json": npm, "yarn.lock": yarn, "Cargo.lock": cargo,
           "poetry.lock": poetry, "uv.lock": uv}


def read(name, text):
    """Return the Lock of a lock file's text, or None when it is of no form read here."""
    try:
        return READERS[name](text)
    except (Unread, KeyError, ValueError, TypeError, AttributeError, RecursionError):
        return None
