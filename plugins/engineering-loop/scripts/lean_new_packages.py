"""Which packages a change brings in: every manifest the loop knows, a raised version or a move not counted."""
import posixpath
import re

import check_dependencies
import check_new_dependencies
from check_sizing import is_test
from gate_base import git

MOST = 200  # changed manifests read
PLATFORM = re.compile(r"(?i)^(php(-.*)?|hhvm|composer(-.*)?|(ext|lib)-.*)$")
DOTNET = re.compile(r"(?i)(\.(cs|fs|vb)proj|(^|/)directory\.build\.props)$")
TAG = r"<PackageReference\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>"
COMMENT = re.compile(r"(\"\"\"[\s\S]*?\"\"\"|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*[\s\S]*?\*/")
USE = (r"(?:\b(?:\w+(?:Implementation|Api|Only|Classpath|Processor)|implementation|api|compile|runtime|classpath"
       r"|annotationProcessor|kapt\w*|ksp\w*)\b|\badd\s*\(\s*['\"]\w+['\"]\s*,)[\s(]*"
       r"(?:(?:enforcedPlatform|platform|testFixtures)\s*\(\s*)?")


def pom(text, _catalog):
    """Return group:artifact of the dependencies and of the plugins that are not Maven's own."""
    text = re.sub(r"<!--[\s\S]*?-->", "", text)
    text = re.sub(r"<(exclusions|dependencyManagement|pluginManagement)>[\s\S]*?</\1>", "", text)
    found = set()
    for kind in ("dependency", "extension", "plugin"):
        for block in re.findall(rf"<{kind}>([\s\S]*?)</{kind}>", text):
            block = re.sub(r"<(dependencies|configuration)>[\s\S]*?</\1>", "", block)
            group, name = (re.search(rf"<{tag}>\s*([^<\s]+)\s*</{tag}>", block) for tag in ("groupId", "artifactId"))
            if name and not (kind == "plugin" and (not group or group[1] == "org.apache.maven.plugins")):
                found.add(f"{group[1] if group else ''}:{name[1]}")
    return found


def gradle(text, catalog):
    """Return group:artifact of what a build file takes in, and "plugin:id" of a plugin with a version."""
    text = COMMENT.sub(lambda hit: hit.group(1) or "", text)
    found = set(re.findall(USE + r"['\"]([\w.-]+:[\w.-]+)(?::[^'\"\n]*)?['\"]", text))
    found |= set(re.findall(r"['\"]([\w-]+(?:\.[\w-]+)+:[\w.-]+):[^'\"\s]*['\"]", text))  # held in a list or a variable
    found |= {f"{group}:{name}" for group, name in re.findall(
        r"\bgroup\s*[:=]\s*['\"]([\w.-]+)['\"]\s*,\s*name\s*[:=]\s*['\"]([\w.-]+)['\"]", text)}
    found |= {f"org.jetbrains.kotlin:kotlin-{name}" for name in re.findall(USE + r"kotlin\(\s*['\"]([\w-]+)", text)}
    found |= {f"plugin:{name}" for name in re.findall(r"\bid[\s(]+['\"]([\w.-]+)['\"]\s*\)?\s*version\b", text)}
    for alias in re.findall(USE + r"libs((?:\.\w+)+)", text):
        found.add(catalog.get(alias[1:], f"libs{alias}"))
    return found


def library(entry):
    """Return group:artifact of a version catalog's library entry, or ''."""
    if isinstance(entry, str):
        return ":".join(entry.split(":")[:2])
    if isinstance(entry, dict):
        return str(entry.get("module") or f"{entry.get('group', '')}:{entry.get('name', '')}").strip(":")
    return ""


def aliases(text):
    """Return {the accessor after `libs.`: group:artifact} of a version catalog."""
    held = check_dependencies.parse_toml(text).get("libraries")
    held = held if isinstance(held, dict) else {}
    return {re.sub(r"[-_]", ".", alias): library(entry) for alias, entry in held.items()}


def catalog_names(text, _catalog):
    """Return what a version catalog declares."""
    plugins = check_dependencies.parse_toml(text).get("plugins")
    ids = {f"plugin:{one.get('id') if isinstance(one, dict) else str(one).split(':')[0]}"
           for one in (plugins.values() if isinstance(plugins, dict) else ())}
    return set(filter(None, aliases(text).values())) | ids


def composer(text, _catalog):
    """Return the packages composer.json requires, the platform's own left out."""
    data = check_dependencies.parse_json(text)
    found = set()
    for key in ("require", "require-dev"):
        held = data.get(key) if isinstance(data, dict) else None
        found |= {name.lower() for name in held or {} if not PLATFORM.match(name)} if isinstance(held, dict) else set()
    return found


def dotnet(text, _catalog):
    """Return the PackageReference names of a .NET project file, in lower case."""
    found = set()
    for attributes in re.findall(TAG, re.sub(r"<!--[\s\S]*?-->", "", text)):
        include = re.search(r"\bInclude\s*=\s*([\"'])(.*?)\1", attributes)
        found |= {name.strip().lower() for name in include[2].split(";") if name.strip()} if include else set()
    return found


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


def catalog_at(repo, revision, path):
    """Return the aliases of the nearest gradle/libs.versions.toml above a build file, else {}."""
    folder = posixpath.dirname(path)
    while True:
        text = text_at(repo, revision, posixpath.join(folder, "gradle", "libs.versions.toml"))
        if text is not None or not folder:
            return aliases(text) if text else {}
        folder = posixpath.dirname(folder)


def others(repo, base, commit, files):
    """Return (new (path, name), [(path, why not read)]) of the manifests the shared reader leaves."""
    added, held, cannot = [], set(), []
    for path in [name for name in files if reader_of(name) and not is_test(name)][:MOST]:
        ecosystem, read = reader_of(path)
        try:
            names = []
            for revision in (base, commit):
                text = text_at(repo, revision, path)
                catalog = catalog_at(repo, revision, path) if read is gradle and text else {}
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


def brought(repo, base, commit, path, name):
    """Say whether a name the shared reader found really is a package that was not there."""
    kind = check_dependencies.manifest_kind(path)
    if posixpath.basename(path).lower().startswith("constraints"):
        return False
    try:
        if kind == "go.mod":
            old = text_at(repo, base, path) or ""
            return stem(name) not in {stem(one) for one in check_dependencies.parse_go_mod(old, [], path)}
        if kind == "package.json":  # an override of a package nobody asks for by name installs none, an alias does
            new = text_at(repo, commit, path) or ""
            return name in check_dependencies.package_json_specs(new) or f"npm:{name}" in new
    except (check_dependencies.CannotCheck, check_dependencies.NotChecked):
        return True
    return True


def find(repo, base, commit):
    """Return (every new package as (path, name), [(path, why it was not read)])."""
    files = sorted(filter(None, git(repo, "diff", "--name-only", "--no-renames", "-z", base, commit).split("\0")))
    added, cannot, _, notes = check_dependencies.check_manifests(repo, base, commit, files)
    added, _, failed = check_new_dependencies.split_moved(repo, base, commit, files, added, notes)
    added = [(path, name) for path, name in added if brought(repo, base, commit, path, name)]
    more, unread = others(repo, base, commit, files)
    return added + more, [*cannot, *failed, *unread]
