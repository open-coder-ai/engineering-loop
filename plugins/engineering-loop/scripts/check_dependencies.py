"""Compare packages added in dependency manifests with the packages a task's plan entry names."""
import fnmatch
import json
import os
import posixpath
import re
import stat
from functools import lru_cache

import loop_md
import loop_paths
from check_sizing import is_test, task_id
from loop_md import section

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

MAX_MANIFEST_BYTES = 1_000_000
MAX_MANIFESTS_PER_RUN = 200
MAX_TOTAL_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 64
MAX_TOML_DEPTH = 128
NUMBER = r"\d+(?:\.\d+)*"
SECTION_START = re.compile(rf"^\s*(?:#{{1,6}}\s+|[-*]\s+)?\**(?:§\s*)?({NUMBER})\**(?:[.):]\s|\s|$)")
MANIFEST_NAMES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dependency_manifests.json")


class CannotCheck(Exception):
    """A manifest cannot be parsed or read safely enough to know its dependency set."""


class NotChecked(Exception):
    """A manifest or dependency section was not read, so no dependency set is claimed."""


REQUIREMENTS_NAME = re.compile(r"(?:.*requirements.*|constraints.*)\.(?:txt|in)")


def manifest_kind(path):
    """Return the manifest format of a path, or None when it is not a dependency manifest the checker reads."""
    parts = path.casefold().split("/")
    name = parts[-1]
    if name == "package.json":
        return "package.json"
    if name in ("pyproject.toml", "go.mod", "cargo.toml"):
        return name
    if REQUIREMENTS_NAME.fullmatch(name) or (name.endswith((".txt", ".in")) and "requirements" in parts[:-1]):
        return "requirements"
    return None


@lru_cache(maxsize=1)
def unread_manifest_patterns():
    """Return the (names, globs) of dependency manifests the checker knows but does not read, from the data file."""
    with open(MANIFEST_NAMES_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return frozenset(name.casefold() for name in data["names"]), tuple(name.casefold() for name in data["globs"])


def unparsed_manifest_reason(path):
    """Return the non-blocking reason for a manifest-looking file, or None."""
    name = posixpath.basename(path).casefold()
    names, globs = unread_manifest_patterns()
    if name in names or any(fnmatch.fnmatchcase(name, pattern) for pattern in globs):
        return "not a supported format"
    return None


def note_section(notes, path, what):
    """Record one file-scoped section the checker did not read."""
    if notes is None:
        raise CannotCheck(f"{path}: {what}")
    notes.append(f"{path}: {what}")


def json_is_too_deep(text, limit=MAX_JSON_DEPTH):
    """Return whether JSON text nests a list or object beyond LIMIT, ignoring braces inside strings."""
    depth, inside, escaped = 0, False, False
    for char in text:
        if inside:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                inside = False
            continue
        if char == '"':
            inside = True
        elif char in "[{":
            depth += 1
            if depth > limit:
                return True
        elif char in "]}":
            depth = max(0, depth - 1)
    return False


def parse_json(text):
    """Parse a small JSON document, with nesting bounded before the parser sees it."""
    if json_is_too_deep(text):
        raise CannotCheck(f"JSON nesting is over {MAX_JSON_DEPTH}")
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        raise CannotCheck(f"not valid JSON: {error}") from error


def npm_alias_target(spec):
    """Return the package targeted by an npm: alias specification, or None for another specification."""
    if not isinstance(spec, str) or not spec.startswith("npm:"):
        return None
    target = spec[4:]
    if target.startswith("@"):
        slash = target.find("/")
        version = target.find("@", slash + 1) if slash >= 0 else -1
    else:
        version = target.find("@")
    return target[:version] if version >= 0 else target


def override_names(entries, found, depth=0):
    """Add the names an overrides table pins, walking nested tables and honoring npm: aliases."""
    for name, spec in entries.items():
        if isinstance(spec, dict) and depth < MAX_JSON_DEPTH:
            found.add(name)
            override_names(spec, found, depth + 1)
        else:
            found.add(npm_alias_target(spec) or name)


PACKAGE_JSON_SECTIONS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
NON_REGISTRY_SPEC = re.compile(
    r"^(?:git\+|git:|github:|gitlab:|bitbucket:|gist:|https?:|file:|link:|portal:|workspace:|[\w.-]+/[\w.-]+(?:#.*)?$)")


def package_json_specs(text):
    """Return {name: spec} for the plain dependency sections of package.json."""
    data = parse_json(text)
    specs = {}
    if isinstance(data, dict):
        for key in PACKAGE_JSON_SECTIONS:
            entries = data.get(key)
            if isinstance(entries, dict):
                specs.update({name: spec for name, spec in entries.items() if isinstance(spec, str)})
    return specs


def parse_package_json(text):
    """Return the names in dependency sections of package.json."""
    data = parse_json(text)
    if not isinstance(data, dict):
        raise CannotCheck("package.json top level is not an object")
    found = set()
    for key in PACKAGE_JSON_SECTIONS + ("overrides", "resolutions"):
        entries = data.get(key, {})
        if not isinstance(entries, dict):
            raise CannotCheck(f"package.json {key} is not an object")
        override_names(entries, found)
    pnpm = data.get("pnpm", {})
    if pnpm:
        if not isinstance(pnpm, dict) or not isinstance(pnpm.get("overrides", {}), dict):
            raise CannotCheck("package.json pnpm.overrides is not an object")
        override_names(pnpm.get("overrides", {}), found)
    return found


def without_comment(line):
    """Return a requirements-style line without a comment introduced by whitespace then '#'."""
    line = line.strip()
    if line.startswith("#"):
        return ""
    return re.split(r"\s#", line, maxsplit=1)[0].strip()


def logical_lines(text):
    """Return requirement lines with backslash continuations joined."""
    lines, held = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.endswith("\\"):
            held += line[:-1] + " "
            continue
        lines.append(held + line)
        held = ""
    if held:
        lines.append(held)
    return lines


def requirement_name(text):
    """Return the distribution name of one PEP 508-ish requirement, or raise CannotCheck."""
    text = text.strip()
    direct = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*@\s*\S+", text)
    if direct:
        return direct.group(1)
    egg = re.search(r"[#&]egg=([A-Za-z0-9][A-Za-z0-9._-]*)", text)
    if "://" in text or text.startswith(("git+", "hg+", "svn+", "bzr+")):
        if egg:
            return egg.group(1)
        raise CannotCheck(f"requirement has no usable package name: {text[:80]}")
    found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*(?=$|[<>=!~;@\s])", text)
    if not found:
        raise CannotCheck(f"requirement is not parseable: {text[:80]}")
    return found.group(1)


def direct_requirement(text):
    """Return whether a requirement comes from a URL, VCS or direct reference, not the package index."""
    return bool(re.search(r"@\s*\S|://|^(?:git|hg|svn|bzr)\+", text.strip()))


def local_requirement(line):
    """Return whether a requirement line is a local path rather than a distribution name."""
    return (line in (".", "..") or bool(re.match(r"^\.\.?\[[^\]]+\](?:\s|$)", line))
            or line.startswith(("./", "../", "/", "~/")) or bool(re.match(r"[A-Za-z]:[\\/]", line)))


def unnamed_requirement_shape(line):
    """Return whether a valid requirements shape need not carry an inline distribution name."""
    lower = line.casefold()
    return ("://" in line or line.startswith(("git+", "hg+", "svn+", "bzr+")) or "${" in line
            or bool(re.search(r"\.(?:whl|zip|tar\.gz|tar\.bz2|tar\.xz)(?:[#?].*)?$", lower)))


SOURCE_OPTION = re.compile(
    r"^(?:-[ifc]|--(?:index-url|extra-index-url|find-links|trusted-host|constraint|no-index)(?![A-Za-z-]))")


def parse_requirements(text, notes=None, path="requirements.txt", sources=None):
    """Return the distribution names of a requirements*.txt file."""
    found = set()
    for line in logical_lines(text):
        line = without_comment(line)
        if not line:
            continue
        include = re.match(r"^(?:-r\s*|--requirement(?:\s+|=)).+$", line)
        if include:
            note_section(notes, path, f"included requirements {line}")
            continue
        if SOURCE_OPTION.match(line):
            note_section(notes, path, f"package source option {line[:80]}")
            continue
        editable = re.match(r"^(?:-e\s*|--editable(?:\s+|=))(.+)$", line)
        requirement = editable.group(1).strip() if editable else line
        if local_requirement(requirement):
            note_section(notes, path, f"local requirement {line}")
            continue
        if requirement.startswith("-") and not editable:
            continue
        try:
            found.add(requirement_name(requirement))
            if sources is not None:
                sources[requirement_name(requirement)] = direct_requirement(requirement)
        except CannotCheck:
            if notes is None or not unnamed_requirement_shape(requirement):
                raise
            note_section(notes, path, f"requirement line {line[:80]}")
    return found


def toml_depth(data, limit=MAX_TOML_DEPTH):
    """Return the nested TOML table depth, iteratively and without counting array elements as keys."""
    maximum, stack = 0, [(data, 0)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, dict):
            depth += 1
            maximum = max(maximum, depth)
            if maximum > limit:
                return maximum
        if isinstance(value, dict):
            stack.extend((child, depth) for child in value.values() if isinstance(child, (dict, list)))
        elif isinstance(value, list):
            stack.extend((child, depth) for child in value if isinstance(child, (dict, list)))
    return maximum


def parse_toml(text):
    """Parse TOML where the standard library has tomllib, turning its failures into CannotCheck."""
    if tomllib is None:
        raise NotChecked("needs Python 3.11+ (no TOML parser here)")
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        raise CannotCheck(f"not valid TOML: {error}") from error
    if toml_depth(data) > MAX_TOML_DEPTH:
        raise CannotCheck(f"TOML table nesting is over {MAX_TOML_DEPTH}")
    return data


def dependency_list_names(entries, context, allow_includes=False, notes=None, path=None, sources=None):
    """Return requirement names in a tomllib dependency list, noting a shape not read."""
    path = path or context
    if not isinstance(entries, list):
        note_section(notes, path, f"{context} (not a dependency list)")
        return set()
    found = set()
    for item in entries:
        if isinstance(item, str):
            try:
                found.add(requirement_name(item))
                if sources is not None:
                    sources[requirement_name(item)] = direct_requirement(item)
            except CannotCheck:
                note_section(notes, path, f"{context} entry {item[:80]}")
        elif allow_includes and isinstance(item, dict) and set(item) == {"include-group"}:
            continue
        else:
            note_section(notes, path, f"{context} (non-string dependency)")
    return found


def keyed_dependency_names(table, context, cargo=False, notes=None, path=None, sources=None):
    """Return dependency keys in a parsed keyed dependency table, with a Cargo package rename honored."""
    path = path or context
    if not isinstance(table, dict):
        note_section(notes, path, f"{context} (not a dependency table)")
        return set()
    found = set()
    for name, spec in table.items():
        renamed = spec.get("package") if cargo and isinstance(spec, dict) else None
        found.add(renamed if isinstance(renamed, str) else name)
        if sources is not None:
            sources[renamed if isinstance(renamed, str) else name] = (
                isinstance(spec, dict) and any(key in spec for key in ("git", "path", "url")))
    return found


DEPENDENCY_SECTION = re.compile(
    r"dependenc|requires(?!-python)|override|constraint|patch|replace|source|before-(?:build|all|test)", re.IGNORECASE)


def audit_toml_sections(data, read, notes, path):
    """Note every dependency-looking TOML table or key the extractor did not read."""
    def visit(table, parents):
        if parents and DEPENDENCY_SECTION.search(parents[-1]):
            dotted = ".".join(parents)
            if dotted not in read:
                note_section(notes, path, f"section {dotted} not read")
            return
        for key, value in table.items():
            child = parents + (key,)
            if DEPENDENCY_SECTION.search(key):
                dotted = ".".join(child)
                if dotted not in read:
                    if key.casefold() == "patch" and isinstance(value, dict):
                        for subkey, subvalue in value.items():
                            if isinstance(subvalue, dict):
                                note_section(notes, path, f"section {dotted}.{subkey} not read")
                    else:
                        note_section(notes, path, f"section {dotted} not read")
            elif isinstance(value, dict):
                visit(value, child)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        visit(item, child)
    visit(data, ())


def parse_pyproject(text, notes=None, path="pyproject.toml", sources=None):
    """Return the package names in pyproject.toml dependency tables."""
    data = parse_toml(text)
    found, read = set(), set()

    def read_list(value, label, includes=False):
        read.add(label)
        found.update(dependency_list_names(value, label, includes, notes, path, sources))

    def read_keyed(value, label):
        read.add(label)
        return keyed_dependency_names(value, label, notes=notes, path=path, sources=sources)

    project = data.get("project", {})
    if not isinstance(project, dict):
        note_section(notes, path, "project table")
    else:
        if "dependencies" in project:
            read_list(project["dependencies"], "project.dependencies")
        optional = project.get("optional-dependencies", {})
        if not isinstance(optional, dict):
            note_section(notes, path, "project.optional-dependencies")
        else:
            read.add("project.optional-dependencies")
            for group, values in optional.items():
                read_list(values, f"project.optional-dependencies.{group}")

    groups = data.get("dependency-groups", {})
    if not isinstance(groups, dict):
        note_section(notes, path, "dependency-groups")
    else:
        read.add("dependency-groups")
        for group, values in groups.items():
            read_list(values, f"dependency-groups.{group}", True)

    build = data.get("build-system", {})
    if not isinstance(build, dict):
        note_section(notes, path, "build-system")
    elif "requires" in build:
        read.add("build-system")
        read_list(build["requires"], "build-system.requires")

    tool = data.get("tool", {})
    if not isinstance(tool, dict):
        return found
    poetry = tool.get("poetry", {})
    if isinstance(poetry, dict):
        for key in ("dependencies", "dev-dependencies"):
            if key in poetry:
                found.update(name for name in read_keyed(poetry[key], f"tool.poetry.{key}")
                             if name.lower() != "python")
        poetry_groups = poetry.get("group", {})
        if isinstance(poetry_groups, dict):
            for group_name, group in poetry_groups.items():
                if isinstance(group, dict) and "dependencies" in group:
                    label = f"tool.poetry.group.{group_name}.dependencies"
                    found.update(name for name in read_keyed(group["dependencies"], label)
                                 if name.lower() != "python")
    uv = tool.get("uv", {})
    if isinstance(uv, dict) and "dev-dependencies" in uv:
        read_list(uv["dev-dependencies"], "tool.uv.dev-dependencies")
    pdm = tool.get("pdm", {})
    if isinstance(pdm, dict) and "dev-dependencies" in pdm:
        pdm_dev = pdm["dev-dependencies"]
        if isinstance(pdm_dev, dict):
            for group, values in pdm_dev.items():
                read_list(values, f"tool.pdm.dev-dependencies.{group}")
        else:
            read.add("tool.pdm.dev-dependencies")
            read_list(pdm_dev, "tool.pdm.dev-dependencies")
    audit_toml_sections(data, read, notes, path)
    return found


def cargo_dependencies(data, notes=None, path="Cargo.toml", sources=None):
    """Return dependency names in the Cargo dependency tables of parsed TOML."""
    found, read = set(), set()

    def read_keyed(value, label):
        read.add(label)
        found.update(keyed_dependency_names(value, label, cargo=True, notes=notes, path=path, sources=sources))

    for key in ("dependencies", "dev-dependencies", "build-dependencies"):
        if key in data:
            read_keyed(data[key], key)
    workspace = data.get("workspace", {})
    if isinstance(workspace, dict) and "dependencies" in workspace:
        read_keyed(workspace["dependencies"], "workspace.dependencies")
    targets = data.get("target", {})
    if isinstance(targets, dict):
        for target_name, target in targets.items():
            if not isinstance(target, dict):
                continue
            for key in ("dependencies", "dev-dependencies", "build-dependencies"):
                if key in target:
                    read_keyed(target[key], f"target.{target_name}.{key}")
    audit_toml_sections(data, read, notes, path)
    return found


def go_mod_code(line):
    """Return one go.mod line up to a comment marker outside a quoted string."""
    if len(line) > MAX_LINE_CHARS:
        raise CannotCheck(f"go.mod has a line over {MAX_LINE_CHARS} characters: {line[:60]}")
    if '"' not in line:
        return line.split("//", 1)[0].strip()
    quoted, escaped = False, False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and line.startswith("//", index):
            return line[:index].strip()
    return line.strip()


def parse_go_mod(text, notes=None, path="go.mod"):
    """Return the module paths in go.mod require directives."""
    found, mode, noted = set(), None, set()

    def note_once(what):
        if what not in noted:
            noted.add(what)
            note_section(notes, path, f"section {what} not read")

    def module_name(module):
        if module.startswith('"'):
            note_once("quoted module paths")
        else:
            found.add(module)

    for raw in text.splitlines():
        line = go_mod_code(raw)
        if not line:
            continue
        if mode:
            if line == ")":
                mode = None
                continue
            if mode == "require":
                fields = line.split()
                if len(fields) < 2:
                    raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
                module_name(fields[0])
            else:
                note_once(f"{mode} directive")
            continue
        directive = re.match(r"^([A-Za-z][A-Za-z0-9_.-]*)\b(.*)$", line)
        if not directive:
            continue
        word, rest = directive.group(1), directive.group(2).strip()
        if word in ("module", "go"):
            continue
        if word == "require" and rest == "(":
            mode = "require"
        elif word == "require":
            fields = rest.split()
            if len(fields) < 2:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            module_name(fields[0])
        elif rest == "(":
            mode = word
            note_once(f"{word} directive")
        else:
            note_once(f"{word} directive")
    if mode:
        raise CannotCheck(f"go.mod {mode} block is not closed")
    return found


def parse_dependencies(path, text, notes=None, sources=None):
    """Return the package names a manifest declares, parsed by its own format."""
    kind = manifest_kind(path)
    text = text.removeprefix("\ufeff")
    if kind is None:
        raise CannotCheck(f"{path} is not a dependency manifest")
    if kind == "package.json":
        found = parse_package_json(text)
    elif kind == "requirements":
        found = parse_requirements(text, notes, path, sources)
    elif kind == "pyproject.toml":
        found = parse_pyproject(text, notes, path, sources)
    elif kind == "go.mod":
        found = parse_go_mod(text, notes, path)
    elif kind == "cargo.toml":
        found = cargo_dependencies(parse_toml(text), notes, path, sources)
    else:
        raise CannotCheck(f"{path} is not a supported format")
    for name in found:
        if len(name) > MAX_NAME_CHARS:
            raise CannotCheck(f"{path} has a package name over {MAX_NAME_CHARS} characters: {name[:60]}")
    return found


def bytes_at_revision(repo, revision, path):
    """Return a manifest's bytes at a revision, None when absent, or raise CannotCheck."""
    code, listing, error = loop_paths.run_git(repo, "ls-tree", "--long", "-z", "--end-of-options", revision, "--", path)
    if code != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {error or 'git ls-tree failed'}")
    if not listing:
        return None
    first = listing.split("\0", 1)[0]
    match = re.match(r"100(?:644|664|755) blob ([0-9a-f]{40,64})\s+(\d+)\t", first)
    if not match:
        raise CannotCheck(f"{path} at {revision} is not a regular blob")
    if int(match.group(2)) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    code, blob, error = loop_paths.run_git(repo, "cat-file", "blob", match.group(1))
    if code != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {error or 'git cat-file failed'}")
    return blob.encode("utf-8", errors="surrogateescape")


def bytes_in_worktree(repo, path):
    """Return a manifest's bytes in the working tree, None when absent, or raise CannotCheck."""
    full = repo
    for component in path.split("/"):
        full = os.path.join(full, component)
        try:
            mode = os.lstat(full).st_mode
        except FileNotFoundError:
            return None
        except OSError as error:
            raise CannotCheck(f"cannot read {path}: {error}") from error
        if stat.S_ISLNK(mode):
            raise CannotCheck(f"{path} has a symlink component at {component}")
    if not stat.S_ISREG(mode):
        raise NotChecked("not a regular file")
    if os.path.getsize(full) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    try:
        with open(full, "rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError as error:
        raise CannotCheck(f"cannot read {path}: {error}") from error
    if len(data) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    return data


def text_of(data, path):
    """Decode a manifest as UTF-8, or raise CannotCheck."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CannotCheck(f"{path} is not valid UTF-8") from error


def task_entry(plan_text, task):
    """Return the lines of one task's entry under '## Tasks', from its heading to the next one."""
    lines, inside = [], False
    for line in section(plan_text, "Tasks"):
        if task_id(line):
            inside = task_id(line) == task.upper()
        if inside:
            lines.append(line)
    return lines


def approach_text(plan_text, number):
    """Return the lines of the numbered approach section, its sub-sections included."""
    lines, inside = [], False
    for line in section(plan_text, "Approach"):
        start = SECTION_START.match(line)
        if start:
            inside = start.group(1) == number or (inside and start.group(1).startswith(number + "."))
        if inside:
            lines.append(line)
    return lines


def plan_text_for(plan_text, task):
    """Return the task entry plus every approach section it cites."""
    entry = task_entry(plan_text, task)
    text = "\n".join(entry)
    found = re.search(r"Approach sections:\s*([^·\n]*)", text)
    parts = [text]
    for number in re.findall(NUMBER, found.group(1) if found else ""):
        parts += approach_text(plan_text, number)
    return "\n".join(parts)


SCOPE_BEFORE = re.compile(r"@[^\s/@]+/$")
VERSION_ELEMENT = re.compile(r"v\d+")
JOINERS = "-_."
VERSION_AFTER = re.compile(r"/v\d+(?![^\W_])")
DOTTED_VERSION = re.compile(r"\d+(?:\.\d+)+(?![^\W_])")
MAX_NAME_CHARS = 1024
MAX_LINE_CHARS = 8192
MAX_LOOKUP_WORK = 1_000_000  # candidate matches tried over one check; past it the check cannot finish in time
LOOKUP_BUDGET = [None]  # set by check_manifests; None means no limit (a direct call)


ALNUM_RUN = re.compile(r"[^\W_]+")


@lru_cache(maxsize=8)
def plan_index(text):
    """Return the lower-cased plan, the start offsets of its letter-and-digit runs by run, and by pair of runs."""
    text = text.casefold()
    starts, pairs, previous = {}, {}, None
    for found in ALNUM_RUN.finditer(text):
        run = found.group()
        starts.setdefault(run, []).append(found.start())
        if previous is not None:
            pairs.setdefault((previous[0], run), []).append(previous[1])
        previous = (run, found.start())
    return text, starts, pairs


def is_version(element):
    """Return whether a Go path element is a major-version suffix such as v2."""
    return bool(VERSION_ELEMENT.fullmatch(element.casefold()))


def left_ok(text, begin):
    """Return whether a match starting at begin is not joined to a further letter or digit, directly or by - _ ."""
    if begin and text[begin - 1].isalnum():
        return False
    return not (begin >= 2 and text[begin - 1] in JOINERS and text[begin - 2].isalnum())


def right_ok(text, end):
    """Return whether a match ending at end is not joined on; `-` and a dotted version (-2.31.0) is not a join."""
    following = text[end:end + 2]
    if following[:1].isalnum():
        return False
    if len(following) == 2 and following[0] in JOINERS and following[1].isalnum():
        return following[0] == "-" and bool(DOTTED_VERSION.match(text, end + 1))
    return True


def match_parts(text, begin, parts, separators):
    """Return the end of parts matched from begin (joined by any run of the separator characters), or -1."""
    position = begin
    for index, part in enumerate(parts):
        if not text.startswith(part, position):
            return -1
        position += len(part)
        if index < len(parts) - 1:
            end = position
            while end < len(text) and text[end] in separators:
                end += 1
            if end == position:
                return -1
            position = end
    return position


def go_forms(name):
    """Return the ways a plan may name a Go module as (path text, version, is a tail, is the bare last element).

    The full path (a /vN suffix is handled by the version rule); the tail that starts right after the host
    (`owner/repo`, `x/sync`); and the last element on its own (`mux`, `pgx`). A tail is not accepted directly after
    `/` (the tail of another path), a bare last element not beside `/`, and a tail does not start with a host-like
    element. A tail from the middle of the path (`x/sync` of `attacker/x/sync`) names nothing.
    """
    elements = [element for element in name.rstrip("/").split("/") if element]
    version = ""
    while len(elements) > 1 and is_version(elements[-1]):
        version = elements.pop().casefold()
    if not elements:
        return []
    forms = [("/".join(elements), version, False, False)]
    if len(elements) > 2 and "." not in elements[1]:
        forms.append(("/".join(elements[1:]), version, True, False))
    if len(elements) > 1 and not is_version(elements[-1]):
        forms.append((elements[-1], version, True, True))
    return forms


def go_version_ends(text, end, version):
    """Return the ends to try after a Go path: past /vN (or /v1 for an unsuffixed module) first, then none."""
    marker = "/" + (version or "v1")
    after = text[end + len(marker):end + len(marker) + 1]
    return ([end + len(marker)] if text.startswith(marker, end) and not after.isalnum() else []) + [end]


def another_version_follows(text, end):
    """Return whether a /vN path element follows (a plan path with another major version)."""
    return bool(VERSION_AFTER.match(text, end))


def forms_for(kind, name):
    """Return (parts, separators, first run, lead, version, tail, bare) for each way the plan may name this package.

    The rule is the manifest's own name, case-insensitively, and nothing else. Python names also match across '-', '_'
    and '.' (PEP 503) and Cargo names across '-' and '_'. A Go module is named by its full path or by a tail of it
    (see go_forms). A plan path without /vN names the module at any major version; a plan path with /vN names only
    that major version (/v1 is the unsuffixed module). A match must start at a letter-and-digit run, so the plan is
    looked up by run, not scanned once per package.
    """
    name = name.casefold()
    if kind in ("requirements", "pyproject.toml", "cargo.toml"):
        separators = "-_" if kind == "cargo.toml" else "-_."
        parts = [part for part in re.split("[" + re.escape(separators) + "]+", name) if part]
        literal = [(parts, separators, "", False, False)] if parts else []
    elif kind == "go.mod":
        literal = [([path], "", version, tail, bare) for path, version, tail, bare in go_forms(name)]
    else:
        literal = [([name], "", "", False, False)] if name else []
    found = []
    for parts, separators, version, tail, bare in literal:
        runs = list(ALNUM_RUN.finditer(parts[0] + "-" + "-".join(parts[1:])))[:2]
        if runs:
            key = tuple(found_run.group() for found_run in runs)
            found.append((parts, separators, key, runs[0].start(), version, tail, bare))
    return found


def bounded_name(text, name, kind="package.json"):
    """Return whether the plan text names this package as a whole, not merely a longer package-shaped word."""
    text, starts, pairs = plan_index(text)
    unscoped = kind == "package.json" and not name.startswith("@")
    go = kind == "go.mod"
    for parts, separators, key, lead, version, tail, bare in forms_for(kind, name):
        for start in (pairs.get(key, ()) if len(key) == 2 else starts.get(key[0], ())):
            if LOOKUP_BUDGET[0] is not None:
                LOOKUP_BUDGET[0] -= 1
                if LOOKUP_BUDGET[0] < 0:
                    raise CannotCheck("the plan holds too many candidate matches to check the package names in time")
            begin = start - lead
            if begin < 0 or not left_ok(text, begin) or (tail and text[begin - 1:begin] == "/"):
                continue
            end = match_parts(text, begin, parts, separators)
            if end < 0:
                continue
            if unscoped and (text.endswith("@", 0, begin)
                             or SCOPE_BEFORE.search(text[max(0, begin - 220):begin])):  # `@scope/pkg` is not `pkg`
                continue
            for stop in (go_version_ends(text, end, version) if go else [end]):
                if right_ok(text, stop) and not (go and another_version_follows(text, stop)) and not (
                        bare and text[stop:stop + 1] == "/"):
                    return True
    return False


def python_name(name):
    """Return the PEP 503 normal form of a Python distribution name without extras."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]).casefold()


def python_plan_names(name, text):
    """Return whether a Python distribution name is named in the plan text."""
    return bounded_name(text, python_name(name), "requirements")


def plan_names(kind, name, text):
    """Return whether a package of this manifest kind is named in the task's plan text."""
    if kind in ("requirements", "pyproject.toml"):
        return python_plan_names(name, text)
    return bounded_name(text, name, kind)


def manifest_move_info(repo, base, head):
    """Return rename map plus added and deleted paths for a committed or worktree diff."""
    if head:
        code, out, error = loop_paths.run_git(
            repo, "diff", "--name-status", "-M", "-z", "--end-of-options", base, head)
        if code != 0:
            raise CannotCheck(f"git cannot list renamed files: {error or 'git diff failed'}")
        parts = [part for part in out.split("\0") if part]  # the output ends with a NUL
        renames, added, deleted = {}, set(), set()
        index = 0
        while index < len(parts):
            width = 3 if parts[index][:1] in ("R", "C") else 2
            if index + width > len(parts):
                raise CannotCheck(f"git diff --name-status output is cut short at {parts[index]}")
            status, path = parts[index], parts[index + 1]
            if status.startswith("R"):
                renames[parts[index + 2]] = path
            elif status == "A":
                added.add(path)
            elif status == "D":
                deleted.add(path)
            index += width
        return renames, added, deleted
    code, out, error = loop_paths.run_git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if code != 0:
        raise CannotCheck(f"git cannot list renamed files: {error or 'git status failed'}")
    parts = [part for part in out.split("\0") if part]
    renames, added, deleted = {}, set(), set()
    index = 0
    while index < len(parts):
        status, path = parts[index][:2], parts[index][2:].lstrip()
        if "R" in status and index + 1 < len(parts):
            renames[path] = parts[index + 1]
            index += 2
            continue
        if "A" in status or "?" in status:
            added.add(path)
        if "D" in status:
            deleted.add(path)
        index += 1
    return renames, added, deleted


def read_manifest_pair(repo, base, head, path, old_path=None):
    """Return the old and new manifest bytes at the two revisions being compared."""
    old_data = bytes_at_revision(repo, base, old_path or path)
    new_data = bytes_at_revision(repo, head, path) if head else bytes_in_worktree(repo, path)
    return old_data, new_data


def manifest_additions(path, old_data, new_data, notes=None):
    """Return package names added between two manifest byte strings."""
    if new_data is None:
        return set()
    old_text = text_of(old_data, path) if old_data is not None else ""
    new_text = text_of(new_data, path)
    old_sources, new_sources = {}, {}
    old = parse_dependencies(path, old_text, notes, old_sources) if old_data is not None else set()
    new = parse_dependencies(path, new_text, notes, new_sources)
    kind = manifest_kind(path)
    if notes is not None:
        for name in sorted(new_sources):
            if not new_sources[name]:
                continue
            if old_data is None or name not in old:
                notes.append(f"{path}: {name} is added from a git or URL source; "
                             "the plan names the package, not that source")
            elif not old_sources.get(name):
                notes.append(f"{path}: source of {name} changed")
    if kind == "package.json" and notes is not None:
        old_specs = package_json_specs(old_text) if old_data is not None else {}
        for name, spec in sorted(package_json_specs(new_text).items()):
            if not NON_REGISTRY_SPEC.match(spec):
                continue
            if name not in old_specs:
                notes.append(f"{path}: {name} is added from {spec[:80]}; the plan names the package, not that source")
            elif spec != old_specs[name]:
                notes.append(f"{path}: {name} now comes from {spec[:80]}")
    if kind in ("requirements", "pyproject.toml"):
        old = {python_name(name) for name in old}
        new = {python_name(name) for name in new}
    return new - old


def added_in_manifest(repo, base, head, path, notes=None, old_path=None):
    """Return the package names a diff adds in one manifest; raise CannotCheck when it cannot be known."""
    old_data, new_data = read_manifest_pair(repo, base, head, path, old_path)
    return manifest_additions(path, old_data, new_data, notes)


READ_MANIFEST_NAMES = ("package.json", "requirements.txt", "pyproject.toml", "Cargo.toml", "go.mod")
MAX_PROBED_FOLDERS = 200


def special_manifests(repo, files):
    """Return the manifests git cannot list because they are not regular files (a FIFO, a socket), by path.

    git skips such a file whether tracked or not, so the five names read here are looked at in each changed folder.
    """
    folders = sorted({posixpath.dirname(path) for path in files} | {""})[:MAX_PROBED_FOLDERS]
    found = []
    for folder in folders:
        for name in READ_MANIFEST_NAMES:
            path = posixpath.join(folder, name)
            try:
                mode = os.lstat(os.path.join(repo, *path.split("/"))).st_mode
            except OSError:
                continue
            if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode) or stat.S_ISDIR(mode)):
                found.append(path)
    return found


def check_manifests(repo, base, head, files, plan_text, task):
    """Return undeclared packages, failures, checked paths and non-blocking notes for a task diff."""
    def looks_like_manifest(path):
        """Return whether a path is a dependency manifest, read or not."""
        return bool(manifest_kind(path) or unparsed_manifest_reason(path))

    dependency_files = [path for path in files if looks_like_manifest(path)]
    dropped, listing_notes, special = [], [], []
    if not head:  # an untracked file under a build-output folder is left out of the changed files
        special = [path for path in special_manifests(repo, files) if path not in files]
        code, out, error = loop_paths.run_git(repo, "ls-files", "--others", "--exclude-standard", "-z")
        if code != 0:
            listing_notes.append(f"(untracked files): git ls-files failed: {error[:80]}")
        dropped = sorted(path for path in out.split("\0") if path and path not in files and looks_like_manifest(path))
    if not dependency_files and not dropped and not listing_notes and not special:
        return [], [], [], []
    text = plan_text_for(plan_text, task)
    LOOKUP_BUDGET[0] = MAX_LOOKUP_WORK
    undeclared, cannot, checked = [], [], []
    notes = (listing_notes + [f"{path}: in a build-output folder, not read" for path in dropped]
             + [f"{path}: not a regular file" for path in special])
    total_bytes, attempted, limited = 0, 0, False
    try:
        renames, added_files, deleted_files = manifest_move_info(repo, base, head)
    except CannotCheck:
        renames, added_files, deleted_files = {}, set(), set()
    deleted_kinds = {manifest_kind(path) for path in deleted_files}
    for path in sorted(dependency_files):
        if is_test(path):
            notes.append(f"{path}: test directory")
            continue
        unparsed = unparsed_manifest_reason(path)
        if unparsed:
            notes.append(f"{path}: {unparsed}")
            continue
        kind = manifest_kind(path)
        if path in added_files and path not in renames and kind in deleted_kinds:
            notes.append(f"{path}: moved manifest not compared")
            continue
        if limited or attempted >= MAX_MANIFESTS_PER_RUN:
            notes.append(f"{path}: limit")
            limited = True
            continue
        attempted += 1
        try:
            old_data, new_data = read_manifest_pair(repo, base, head, path, renames.get(path))
            if head and old_data is None and loop_md.is_build_output(path):  # the worktree mode leaves these out too
                raise NotChecked("in a build-output folder, not read")
            size = (len(old_data) if old_data is not None else 0) + (len(new_data) if new_data is not None else 0)
            if total_bytes + size > MAX_TOTAL_MANIFEST_BYTES:
                notes.append(f"{path}: limit")
                limited = True
                continue
            total_bytes += size
            added = manifest_additions(path, old_data, new_data, notes)
            if new_data is not None:  # a deleted manifest adds nothing and claims nothing
                checked.append(path)
        except NotChecked as error:
            notes.append(f"{path}: {error}")
            continue
        except CannotCheck as error:
            cannot.append((path, str(error)))
            continue
        except Exception as error:  # noqa: BLE001 - a checker bug must not read as a verdict on the plan
            cannot.append((path, f"unexpected {type(error).__name__}: {error}"))
            continue
        kind = manifest_kind(path)
        try:
            undeclared += [(path, name) for name in sorted(added) if not plan_names(kind, name, text)]
        except CannotCheck as error:
            cannot.append((path, str(error)))
    LOOKUP_BUDGET[0] = None
    notes = list(dict.fromkeys(notes))
    checked = [path for path in checked if not any(note.startswith(path + ": ") for note in notes)]
    return undeclared, cannot, checked, notes
