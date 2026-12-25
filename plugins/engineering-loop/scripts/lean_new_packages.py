"""Which packages a change brings in: every manifest the loop knows, a raised version or a move not counted."""
import posixpath
import re
from collections import Counter

import check_dependencies
import check_new_dependencies
from check_sizing import is_test
from gate_base import git

MOST = 200  # changed manifests read
PLATFORM = re.compile(r"(?i)^(php(-.*)?|hhvm|composer(-.*)?|(ext|lib)-.*)$")
DOTNET = re.compile(r"(?i)(\.(cs|fs|vb)proj|(^|/)directory\.build\.props)$")
# A manifest is a stranger's file: each is walked once, and no pattern here can try one stretch of text twice.
ELEMENT = re.compile(r"<PackageReference\b((?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*)>")
INCLUDE = re.compile(r"\bInclude\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
TAG = re.compile(r"<([^<>]*)>")
OUTSIDE = ("exclusions", "dependencyManagement", "pluginManagement")  # what stands in these is not taken in
TOKEN = re.compile(r"(?P<triple>\"\"\"|''')|(?P<text>\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])*'?)"
                   r"|(?P<line>//[^\n]*)|(?P<block>/\*)|(?P<word>\w+(?:\.\w+)*)|(?P<mark>\S)")
USES = ("implementation", "api", "compile", "runtime", "classpath", "annotationProcessor")
ENDINGS = ("Implementation", "Api", "Only", "Classpath", "Processor")
WRAPPERS = ("enforcedPlatform", "platform", "testFixtures")
COORDINATE = re.compile(r"([\w.-]+:[\w.-]+)(?::[^'\"\n]*)?")
HELD = re.compile(r"([\w-]+(?:\.[\w-]+)+:[\w.-]+):[^'\"\s]*")  # in a list or a variable
SIMPLE = re.compile(r"[\w.-]+")


def uncommented(text):
    """Return XML without its comments; one that is never closed stays as text."""
    kept, at = [], 0
    while (start := text.find("<!--", at)) >= 0:
        end = text.find("-->", start + 4)
        if end < 0:
            break
        kept.append(text[at:start])
        at = end + 3
    return "".join([*kept, text[at:]])


def pom(text, _catalog):
    """Return group:artifact of the dependencies and of the plugins that are not Maven's own."""
    text = uncommented(text)
    stack, opened, found, after = [], Counter(), set(), 0
    for tag in TAG.finditer(text):
        inside = tag[1].strip()
        before, after = after, tag.end()
        if not inside or inside[0] in "!?" or inside.endswith("/"):
            continue
        name = inside.lstrip("/").split(None, 1)[0] if inside.lstrip("/") else ""
        if inside[0] != "/":
            stack.append((name, {}))
            opened[name] += 1
            continue
        if not opened[name]:
            continue
        while True:  # an element left open ends with the one around it
            last, ids = stack.pop()
            opened[last] -= 1
            if last == name:
                break
        if name in ("groupId", "artifactId") and stack:
            value = text[before:tag.start()].strip()
            if value and len(value.split()) == 1:
                stack[-1][1].setdefault(name, value)
        elif name in ("dependency", "extension", "plugin") and not any(opened[one] for one in OUTSIDE):
            group, artifact = ids.get("groupId", ""), ids.get("artifactId")
            if artifact and not (name == "plugin" and group in ("", "org.apache.maven.plugins")):
                found.add(f"{group}:{artifact}")
    return found


def tokens(text):
    """Return a build file as (kind, value): word, text (a string's inside) and mark; comments are left out."""
    found, at = [], 0
    while hit := TOKEN.search(text, at):
        kind, value, at = hit.lastgroup, hit.group(), hit.end()
        if kind in ("triple", "block"):
            end = text.find(value if kind == "triple" else "*/", at)
            at = len(text) if end < 0 else end + len(value if kind == "triple" else "*/")
        elif kind == "text":
            if len(value) > 1 and value[-1] == value[0]:
                found.append(("text", value[1:-1]))
        elif kind != "line":
            found.append((kind, value))
    return found + [("end", "")] * 8  # so that a look ahead never runs off


def taken(words, at, catalog):
    """Return what the tokens from `at` on name as a package, or ''."""
    while words[at] == ("mark", "("):
        at += 1
    if words[at][0] == "word" and words[at][1] in WRAPPERS and words[at + 1] == ("mark", "("):
        at += 2
    kind, value = words[at]
    if kind == "text":
        hit = COORDINATE.fullmatch(value)
        return hit[1] if hit else ""
    if kind == "word" and value.startswith("libs."):
        return catalog.get(value[5:], value)
    if kind == "word" and value == "kotlin" and words[at + 1] == ("mark", "(") and words[at + 2][0] == "text":
        hit = re.match(r"[\w-]+", words[at + 2][1])
        return f"org.jetbrains.kotlin:kotlin-{hit[0]}" if hit else ""
    return ""


def mapped(words, at):
    """Return group:name of `group: "g", name: "a"` from the word `group` at `at`, or ''."""
    sign = (("mark", ":"), ("mark", "="))
    shape = (words[at + 1] in sign and words[at + 2][0] == "text" and words[at + 3] == ("mark", ",")
             and words[at + 4] == ("word", "name") and words[at + 5] in sign and words[at + 6][0] == "text")
    if not shape or not (SIMPLE.fullmatch(words[at + 2][1]) and SIMPLE.fullmatch(words[at + 6][1])):
        return ""
    return f"{words[at + 2][1]}:{words[at + 6][1]}"


def gradle(text, catalog):
    """Return group:artifact of what a build file takes in, and "plugin:id" of a plugin with a version."""
    words, found = tokens(text), set()
    for at, (kind, value) in enumerate(words):
        if kind == "text":
            if hit := HELD.fullmatch(value):
                found.add(hit[1])
            continue
        if kind != "word":
            continue
        last = value.rsplit(".", 1)[-1]
        if last in USES or last.startswith(("kapt", "ksp")) or last.endswith(ENDINGS) and last not in ENDINGS:
            found.add(taken(words, at + 1, catalog))
        elif last == "add" and words[at + 1] == ("mark", "(") and words[at + 2][0] == "text" \
                and words[at + 3] == ("mark", ","):
            found.add(taken(words, at + 4, catalog))
        elif last == "group":
            found.add(mapped(words, at))
        elif last == "id":
            after = at + 1 + (words[at + 1] == ("mark", "("))
            if words[after][0] == "text" and SIMPLE.fullmatch(words[after][1]):
                then = after + 1 + (words[after + 1] == ("mark", ")"))
                found.add(f"plugin:{words[after][1]}" if words[then] == ("word", "version") else "")
    return found - {""}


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
    for element in ELEMENT.finditer(uncommented(text)):
        include = INCLUDE.search(element[1])
        names = (include[1] or include[2] or "").split(";") if include else []
        found |= {name.strip().lower() for name in names if name.strip()}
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
