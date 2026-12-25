"""Which packages a change brings in: every manifest the loop knows, a raised version or a move not counted."""
import posixpath
import re

import check_dependencies
import check_new_dependencies
from check_sizing import is_test
from gate_base import git
from lean_new_readers import aliases, catalog_names, composer, dotnet, gradle, pom

MOST = 200  # changed manifests read
DOTNET = re.compile(r"(?i)(\.(cs|fs|vb)proj|(^|/)directory\.build\.props)$")


def reader_of(path):
    """Return (ecosystem, reader) of a manifest the shared reader does not read, or None."""
    name = posixpath.basename(path).lower()
    if name == "pom.xml":
        return "jvm", pom
    if name.endswith((".gradle", ".gradle.kts")):
        return "jvm", gradle
    if name.endswith(".versions.toml"):
        return "jvm", catalog_names
    if name == "composer.json":
        return "composer", composer
    return ("dotnet", dotnet) if DOTNET.search(path) else None


def text_at(repo, revision, path):
    """Return a file's text at a revision, or None when it is not there."""
    data = check_dependencies.bytes_at_revision(repo, revision, path)
    return None if data is None else check_dependencies.text_of(data, path)


def catalog_at(repo, revision, path, seen):
    """Return the aliases of the nearest gradle/libs.versions.toml above a build file, else {}; `seen` keeps them."""
    folder = posixpath.dirname(path)
    while True:
        at = (revision, posixpath.join(folder, "gradle", "libs.versions.toml"))
        if at not in seen:
            text = text_at(repo, *at)
            seen[at] = None if text is None else aliases(text)
        if seen[at] is not None or not folder:
            return seen[at] or {}
        folder = posixpath.dirname(folder)


def others(repo, base, commit, files):
    """Return (new (path, name), [(path, why not read)]) of the manifests the shared reader leaves."""
    added, held, cannot, seen = [], set(), [], {}
    for path in [name for name in files if reader_of(name) and not is_test(name)][:MOST]:
        ecosystem, read = reader_of(path)
        try:
            names = []
            for revision in (base, commit):
                text = text_at(repo, revision, path)
                catalog = catalog_at(repo, revision, path, seen) if read is gradle and text else {}
                names.append(set() if text is None else read(text, catalog))
                if revision == base:
                    held |= {(ecosystem, one) for one in catalog.values()}  # declared already, though not used here
        except (check_dependencies.CannotCheck, check_dependencies.NotChecked) as error:
            cannot.append((path, str(error)))
            continue
        held |= {(ecosystem, name) for name in names[0]}
        added += [(ecosystem, path, name) for name in sorted(names[1] - names[0])]
    return [(path, name) for ecosystem, path, name in added if (ecosystem, name) not in held], cannot


def stem(name):
    """Return a go module path without its major version: a raised major version is the same package."""
    return re.sub(r"[./]v\d+$", "", name)


def brought(repo, base, commit, path, name, seen):
    """Say whether a name the shared reader found really is a package that was not there; `seen` keeps a file."""
    kind = check_dependencies.manifest_kind(path)
    if posixpath.basename(path).lower().startswith("constraints"):
        return False
    try:
        if kind == "go.mod":
            if path not in seen:
                old = check_dependencies.parse_go_mod(text_at(repo, base, path) or "", [], path)
                seen[path] = {stem(one) for one in old}
            return stem(name) not in seen[path]
        if kind == "package.json":  # an override of a package nobody asks for by name installs none, an alias does
            if path not in seen:
                new = text_at(repo, commit, path) or ""
                aliased = set(re.findall(r'npm:((?:@[^@/"]{1,214}/)?[^@"/]{1,214})', new))
                seen[path] = (check_dependencies.package_json_specs(new), aliased)
            return name in seen[path][0] or name in seen[path][1]
    except (check_dependencies.CannotCheck, check_dependencies.NotChecked):
        return True
    return True


def said(why):
    """Return why a manifest was not read, a size over the limit said as that."""
    return f"too large: {why}" if re.search(r" is over \d+ bytes$", why) else why


def find(repo, base, commit):
    """Return (every new package as (path, name), [(path, why it was not read)])."""
    files = sorted(filter(None, git(repo, "diff", "--name-only", "--no-renames", "-z", base, commit).split("\0")))
    added, cannot, _, notes = check_dependencies.check_manifests(repo, base, commit, files)
    added, _, failed = check_new_dependencies.split_moved(repo, base, commit, files, added, notes)
    seen = {}
    added = [(path, name) for path, name in added if brought(repo, base, commit, path, name, seen)]
    more, unread = others(repo, base, commit, files)
    return added + more, [(path, said(why)) for path, why in [*cannot, *failed, *unread]]
