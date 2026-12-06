"""Compare packages added in dependency manifests with the packages a task's plan entry names."""
import json
import os
import posixpath
import re
import stat
from bisect import bisect_left
from functools import lru_cache
from xml.etree import ElementTree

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
NAME_CONTINUATION = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.+/@:-[]")
AFTER_CONTINUATION = NAME_CONTINUATION - {"@", ":"}  # those two can introduce a version in a plan entry


class CannotCheck(Exception):
    """A manifest cannot be parsed or read safely enough to know its dependency set."""


class NotChecked(Exception):
    """A manifest or dependency section was not read, so no dependency set is claimed."""


def manifest_kind(path):
    """Return the manifest format of a path, or None when it is not a dependency manifest."""
    name = posixpath.basename(path).casefold()
    if name == "package.json":
        return "package.json"
    if re.fullmatch(r"requirements.*\.txt", name):
        return "requirements"
    if name in ("pyproject.toml", "go.mod", "cargo.toml", "gemfile", "pom.xml", "build.gradle"):
        return name
    return None


LOCKFILE_NAMES = frozenset((
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "poetry.lock", "cargo.lock", "go.sum",
    "gemfile.lock", "pnpm-lock.yaml", "pipfile.lock", "gradle.lockfile", "uv.lock", "pdm.lock",
))


def unparsed_manifest_reason(path):
    """Return why a dependency file has no reader here, or None when it is not such a file."""
    name = posixpath.basename(path).casefold()
    if name == "build.gradle.kts":
        return "Gradle Kotlin DSL manifest"
    if name == "libs.versions.toml":
        return "Gradle version catalog"
    if name in LOCKFILE_NAMES:
        return "lockfile"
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


def parse_package_json(text):
    """Return the names in dependency sections of package.json."""
    data = parse_json(text)
    if not isinstance(data, dict):
        raise CannotCheck("package.json top level is not an object")
    found = set()
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        entries = data.get(key, {})
        if not isinstance(entries, dict):
            raise CannotCheck(f"package.json {key} is not an object")
        for name, spec in entries.items():
            found.add(npm_alias_target(spec) or name)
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


def local_requirement(line):
    """Return whether a requirement line is a local path rather than a distribution name."""
    return (line in (".", "..") or bool(re.match(r"^\.\.?\[[^\]]+\](?:\s|$)", line))
            or line.startswith(("./", "../", "/", "~/")) or bool(re.match(r"[A-Za-z]:[\\/]", line)))


def unnamed_requirement_shape(line):
    """Return whether a valid requirements shape need not carry an inline distribution name."""
    lower = line.casefold()
    return ("://" in line or line.startswith(("git+", "hg+", "svn+", "bzr+")) or "${" in line
            or bool(re.search(r"\.(?:whl|zip|tar\.gz|tar\.bz2|tar\.xz)(?:[#?].*)?$", lower)))


def parse_requirements(text, notes=None, path="requirements.txt"):
    """Return the distribution names of a requirements*.txt file."""
    found = set()
    for line in logical_lines(text):
        line = without_comment(line)
        if not line:
            continue
        include = re.match(r"^(?:-r|--requirement)(?:\s+|=).+$", line)
        if include:
            if notes is not None:
                notes.append(f"included requirements {line}")
            continue
        editable = re.match(r"^(?:-e|--editable)\s+(.+)$", line)
        requirement = editable.group(1).strip() if editable else line
        if local_requirement(requirement):
            if notes is not None:
                notes.append(f"local requirement {line}")
            continue
        if requirement.startswith("-") and not editable:
            continue
        try:
            found.add(requirement_name(requirement))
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


def dependency_list_names(entries, context, allow_includes=False, notes=None, path=None):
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
            except CannotCheck:
                note_section(notes, path, f"{context} entry {item[:80]}")
        elif allow_includes and isinstance(item, dict) and set(item) == {"include-group"}:
            continue
        else:
            note_section(notes, path, f"{context} (non-string dependency)")
    return found


def keyed_dependency_names(table, context, cargo=False, notes=None, path=None):
    """Return dependency keys in a parsed keyed dependency table, with a Cargo package rename honored."""
    path = path or context
    if not isinstance(table, dict):
        note_section(notes, path, f"{context} (not a dependency table)")
        return set()
    found = set()
    for name, spec in table.items():
        renamed = spec.get("package") if cargo and isinstance(spec, dict) else None
        found.add(renamed if isinstance(renamed, str) else name)
    return found


def parse_pyproject(text, notes=None, path="pyproject.toml"):
    """Return the package names in pyproject.toml dependency tables."""
    data = parse_toml(text)
    found = set()

    def read_list(value, label, includes=False):
        found.update(dependency_list_names(value, label, includes, notes, path))

    def read_keyed(value, label):
        return keyed_dependency_names(value, label, notes=notes, path=path)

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
            for group, values in optional.items():
                read_list(values, f"project.optional-dependencies.{group}")

    groups = data.get("dependency-groups", {})
    if not isinstance(groups, dict):
        note_section(notes, path, "dependency-groups")
    else:
        for group, values in groups.items():
            read_list(values, f"dependency-groups.{group}", True)

    build = data.get("build-system", {})
    if not isinstance(build, dict):
        note_section(notes, path, "build-system")
    elif "requires" in build:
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
            read_list(pdm_dev, "tool.pdm.dev-dependencies")
    return found


def cargo_dependencies(data, notes=None, path="Cargo.toml"):
    """Return dependency names in the Cargo dependency tables of parsed TOML."""
    found = set()

    def read_keyed(value, label):
        found.update(keyed_dependency_names(value, label, cargo=True, notes=notes, path=path))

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
    return found


def go_mod_code(line):
    """Return one go.mod line up to a comment marker outside a quoted string."""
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
    found, mode = set(), None
    replace_noted, quoted_noted = False, False

    def module_name(module):
        nonlocal quoted_noted
        if module.startswith('"'):
            if not quoted_noted:
                note_section(notes, path, "quoted module paths")
                quoted_noted = True
            return
        found.add(module)

    for raw in text.splitlines():
        line = go_mod_code(raw)
        if not line:
            continue
        if mode:
            if line == ")":
                mode = None
                continue
            if mode == "replace":
                if not replace_noted:
                    note_section(notes, path, "replace directives")
                    replace_noted = True
                continue
            fields = line.split()
            if len(fields) < 2:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            module_name(fields[0])
            continue
        if re.fullmatch(r"require\s*\(", line):
            mode = "require"
            continue
        if re.fullmatch(r"replace\s*\(", line):
            mode = "replace"
            continue
        if line.startswith("require"):
            fields = line.split()
            if len(fields) < 3:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            module_name(fields[1])
        elif line.startswith("replace") and not replace_noted:
            note_section(notes, path, "replace directives")
            replace_noted = True
    if mode:
        raise CannotCheck(f"go.mod {mode} block is not closed")
    return found


def parse_gemfile(text, notes=None):
    """Return the gem names in statically named Gemfile gem lines."""
    found = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"gem(?=\s|\(|['\"])", stripped):
            found_match = re.match(r"gem\s*(?:\(\s*)?['\"]([^'\"]+)['\"]", stripped)
            if found_match:
                found.add(found_match.group(1))
            elif notes is not None:
                notes.append(f"Gemfile gem line {stripped[:80]}")
        elif re.match(r"gemspec\b", stripped):
            if notes is not None:
                notes.append("gemspec (gem dependencies are declared in the gemspec)")
        elif re.match(r"eval_gemfile\b", stripped):
            if notes is not None:
                notes.append(f"Gemfile include {stripped[:80]}")
    return found


def local_tag(tag):
    """Return an XML tag name without its namespace."""
    return tag.rsplit("}", 1)[-1]


def parse_pom(text, notes=None, path="pom.xml"):
    """Return groupId:artifactId for dependency entries in pom.xml, with no DTD or entities."""
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise CannotCheck("pom.xml has a DOCTYPE or entity declaration")
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, RecursionError) as error:
        raise CannotCheck(f"not valid XML: {error}") from error
    found = set()
    for parent in root.iter():
        if local_tag(parent.tag) != "dependencies":
            continue
        for dependency in parent:
            if local_tag(dependency.tag) != "dependency":
                continue
            values = {local_tag(child.tag): (child.text or "").strip() for child in dependency}
            group, artifact = values.get("groupId"), values.get("artifactId")
            if not group or not artifact:
                raise CannotCheck("pom.xml dependency has no groupId and artifactId")
            if "${" in group or "${" in artifact:
                note_section(notes, path, "property dependency coordinate")
                continue
            found.add(f"{group}:{artifact}")
    return found


def without_strings(line):
    """Return a Gradle line with quoted strings replaced, for counting braces outside them."""
    result, quote, escaped = [], None, False
    for char in line:
        if quote is None:
            if char in "'\"":
                quote = char
                result.append("''")
            else:
                result.append(char)
        elif escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == quote:
            quote = None
    return "".join(result)


def quoted_value_after_key(line, key):
    """Return a quoted map value for a Gradle key, using a forward scan only."""
    start = 0
    while True:
        found = line.find(key, start)
        if found < 0:
            return None
        before = line[found - 1] if found else ""
        after = found + len(key)
        if (before.isalnum() or before == "_") or (after < len(line) and (line[after].isalnum() or line[after] == "_")):
            start = after
            continue
        position = after
        while position < len(line) and line[position].isspace():
            position += 1
        if position >= len(line) or line[position] != ":":
            start = after
            continue
        position += 1
        while position < len(line) and line[position].isspace():
            position += 1
        if position >= len(line) or line[position] not in "'\"":
            start = after
            continue
        quote = line[position]
        cursor, escaped = position + 1, False
        while cursor < len(line):
            if escaped:
                escaped = False
            elif line[cursor] == "\\":
                escaped = True
            elif line[cursor] == quote:
                return line[position + 1:cursor]
            cursor += 1
        return None


def gradle_catalog_alias(line):
    """Return the version-catalog accessor on a Gradle dependency line, or None."""
    found = re.search(r"\blibs(?:\.[A-Za-z_][A-Za-z0-9_-]*)+", line)
    return found.group() if found else None


def gradle_is_local(line):
    """Return whether a Gradle line names an in-repo project or local files."""
    return bool(re.search(r"\b(?:project|files|fileTree)\s*\(", line)
                or re.search(r"\bprojects(?:\.[A-Za-z_][A-Za-z0-9_-]*)+", line))


def gradle_dependency_configuration(line):
    """Return whether a line has the shape of a Gradle dependency configuration."""
    found = re.match(r"^([A-Za-z]\w*)(?:\s|\()", line)
    if not found:
        return False
    name = found.group(1)
    common = {"api", "implementation", "compile", "runtime", "classpath", "kapt", "annotationProcessor",
              "checkstyle", "pmd", "jacoco"}
    return name in common or name.endswith(
        ("Implementation", "Api", "CompileOnly", "RuntimeOnly", "Compile", "Runtime", "Classpath", "Processor", "Only"))


def gradle_package(line, notes=None):
    """Return group:artifact for one Gradle dependency line, or None when it names no external package."""
    if gradle_is_local(line):
        return None
    alias = gradle_catalog_alias(line)
    if alias:
        if notes is not None:
            notes.append(f"version-catalog alias {alias} (the package is declared in libs.versions.toml)")
        return None
    group, name = quoted_value_after_key(line, "group"), quoted_value_after_key(line, "name")
    if group is not None and name is not None:
        return f"{group}:{name}"
    quoted = re.findall(r"['\"]([^'\"]+)['\"]", line)
    for value in quoted:
        parts = value.split(":")
        if len(parts) >= 2 and all(parts[:2]):
            return f"{parts[0]}:{parts[1]}"
    return None


def parse_gradle(text, notes=None):
    """Return group:artifact for external packages in the dependencies block of build.gradle."""
    found, inside, depth = set(), False, 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("/*", "*", "//")):
            continue
        code = without_strings(line)
        if not inside and re.search(r"\bdependencies\s*\{", code):
            inside = True
            depth = code.count("{") - code.count("}")
            line = line.split("{", 1)[1] if "{" in line else ""
        elif not inside:
            continue
        if inside:
            package = gradle_package(line, notes)
            if package:
                found.add(package)
            elif (gradle_dependency_configuration(line) and not line.startswith(("}", "constraints", "exclude"))
                  and not gradle_is_local(line) and not gradle_catalog_alias(line) and notes is not None):
                notes.append(f"Gradle dependency {line[:80]}")
            depth += without_strings(line).count("{") - without_strings(line).count("}")
            if depth <= 0:
                inside = False
    if inside:
        raise CannotCheck("build.gradle dependencies block is not closed")
    return found


def parse_dependencies(path, text, notes=None):
    """Return the package names a manifest declares, parsed by its own format."""
    kind = manifest_kind(path)
    text = text.removeprefix("\ufeff")
    if kind is None:
        raise CannotCheck(f"{path} is not a dependency manifest")
    if kind == "package.json":
        return parse_package_json(text)
    if kind == "requirements":
        return parse_requirements(text, notes, path)
    if kind == "pyproject.toml":
        return parse_pyproject(text, notes, path)
    if kind == "go.mod":
        return parse_go_mod(text, notes, path)
    if kind == "cargo.toml":
        return cargo_dependencies(parse_toml(text), notes, path)
    if kind == "gemfile":
        return parse_gemfile(text, notes)
    if kind == "pom.xml":
        return parse_pom(text, notes, path)
    return parse_gradle(text, notes)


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
        raise CannotCheck(f"{path} is not a regular file")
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


@lru_cache(maxsize=8)
def plan_tokens(text):
    """Return the sorted maximal package-shaped tokens in one plan text."""
    tokens, current = set(), []
    for char in text:
        if char in NAME_CONTINUATION:
            current.append(char)
        elif current:
            tokens.add("".join(current))
            current.clear()
    if current:
        tokens.add("".join(current))
    return tuple(sorted(tokens))


def bounded_name(text, name):
    """Return whether text names a package, not merely a longer package-shaped word."""
    if not name:
        return False
    tokens = plan_tokens(text)
    index = bisect_left(tokens, name)
    if index >= len(tokens):
        return False
    token = tokens[index]
    if token == name:
        return True
    return len(token) > len(name) and token.startswith(name) and token[len(name)] in "@:"


PYTHON_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


def python_name(name):
    """Return the PEP 503 normal form of a Python distribution name without extras."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]).casefold()


@lru_cache(maxsize=8)
def python_plan_token_set(text):
    """Return the normalized Python name-shaped tokens in one plan text."""
    return frozenset(python_name(found.group()) for found in PYTHON_NAME.finditer(text))


def python_plan_names(name, text):
    """Return whether a Python distribution name is one whole name-shaped token in the plan text."""
    return python_name(name) in python_plan_token_set(text)


def plan_names(kind, name, text):
    """Return whether a package of this manifest kind is named in the task's plan text."""
    if kind in ("requirements", "pyproject.toml"):
        return python_plan_names(name, text)
    return bounded_name(text, name)


def read_manifest_pair(repo, base, head, path):
    """Return the old and new manifest bytes at the two revisions being compared."""
    old_data = bytes_at_revision(repo, base, path)
    new_data = bytes_at_revision(repo, head, path) if head else bytes_in_worktree(repo, path)
    return old_data, new_data


def manifest_additions(path, old_data, new_data, notes=None):
    """Return package names added between two manifest byte strings."""
    if new_data is None:
        return set()
    old_text = text_of(old_data, path) if old_data is not None else ""
    new_text = text_of(new_data, path)
    old = parse_dependencies(path, old_text, notes) if old_data is not None else set()
    new = parse_dependencies(path, new_text, notes)
    kind = manifest_kind(path)
    if kind in ("requirements", "pyproject.toml"):
        old = {python_name(name) for name in old}
        new = {python_name(name) for name in new}
    return new - old


def added_in_manifest(repo, base, head, path, notes=None):
    """Return the package names a diff adds in one manifest; raise CannotCheck when it cannot be known."""
    old_data, new_data = read_manifest_pair(repo, base, head, path)
    return manifest_additions(path, old_data, new_data, notes)


def check_manifests(repo, base, head, files, plan_text, task):
    """Return undeclared packages, failures, checked paths and non-blocking notes for a task diff."""
    dependency_files = [
        path for path in files
        if (manifest_kind(path) or unparsed_manifest_reason(path)) and not is_test(path)
    ]
    if not dependency_files:
        return [], [], [], []
    text = plan_text_for(plan_text, task)
    undeclared, cannot, checked, notes = [], [], [], []
    total_bytes, attempted, limited = 0, 0, False
    for path in sorted(dependency_files):
        unparsed = unparsed_manifest_reason(path)
        if unparsed:
            notes.append(f"{path}: {unparsed}")
            continue
        if limited or attempted >= MAX_MANIFESTS_PER_RUN:
            notes.append("limit")
            limited = True
            continue
        attempted += 1
        try:
            old_data, new_data = read_manifest_pair(repo, base, head, path)
            size = (len(old_data) if old_data is not None else 0) + (len(new_data) if new_data is not None else 0)
            if total_bytes + size > MAX_TOTAL_MANIFEST_BYTES:
                notes.append("limit")
                limited = True
                continue
            total_bytes += size
            added = manifest_additions(path, old_data, new_data, notes)
            checked.append(path)
        except NotChecked as error:
            notes.append(f"{path}: {error}")
            continue
        except CannotCheck as error:
            cannot.append((path, str(error)))
            continue
        kind = manifest_kind(path)
        undeclared += [(path, name) for name in sorted(added) if not plan_names(kind, name, text)]
    return undeclared, cannot, checked, list(dict.fromkeys(notes))
