"""Compare packages added in dependency manifests with the packages a task's plan entry names."""
import json
import os
import posixpath
import re
import stat
from xml.etree import ElementTree

import loop_paths
from check_sizing import task_id
from loop_md import section

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

MAX_MANIFEST_BYTES = 1_000_000
MAX_JSON_DEPTH = 64
NUMBER = r"\d+(?:\.\d+)*"
SECTION_START = re.compile(rf"^\s*(?:#{{1,6}}\s+|[-*]\s+)?\**(?:§\s*)?({NUMBER})\**(?:[.):]\s|\s|$)")
NAME_CONTINUATION = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.+/@:-[]")
AFTER_CONTINUATION = NAME_CONTINUATION - {"@", ":"}  # those two can introduce a version in a plan entry


class CannotCheck(Exception):
    """A manifest cannot be parsed or read safely enough to know its dependency set."""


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


def parse_package_json(text):
    """Return the names in dependencies and devDependencies of package.json."""
    data = parse_json(text)
    if not isinstance(data, dict):
        raise CannotCheck("package.json top level is not an object")
    found = set()
    for key in ("dependencies", "devDependencies"):
        entries = data.get(key, {})
        if not isinstance(entries, dict):
            raise CannotCheck(f"package.json {key} is not an object")
        found.update(entries)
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
    direct = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*@\s*\S+", text)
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


def parse_requirements(text):
    """Return the distribution names of a requirements*.txt file."""
    found = set()
    for line in logical_lines(text):
        line = without_comment(line)
        if not line:
            continue
        editable = re.match(r"^(?:-e|--editable)\s+(.+)$", line)
        if editable:
            line = editable.group(1).strip()
        elif line.startswith("-"):
            continue
        found.add(requirement_name(line))
    return found


def parse_toml(text):
    """Parse TOML where the standard library has tomllib, turning its failures into CannotCheck."""
    if tomllib is None:
        raise CannotCheck("tomllib is not in this Python's standard library")
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        raise CannotCheck(f"not valid TOML: {error}") from error


def parse_pyproject(text):
    """Return the package names in a pyproject.toml's PEP 621 dependency lists."""
    data = parse_toml(text)
    project = data.get("project", {})
    if not isinstance(project, dict):
        raise CannotCheck("pyproject.toml project is not a table")
    found = set()
    entries = project.get("dependencies", [])
    if not isinstance(entries, list) or not all(isinstance(item, str) for item in entries):
        raise CannotCheck("pyproject.toml project.dependencies is not a list of strings")
    found.update(requirement_name(item) for item in entries)
    optional = project.get("optional-dependencies", {})
    if not isinstance(optional, dict):
        raise CannotCheck("pyproject.toml project.optional-dependencies is not a table")
    for group, values in optional.items():
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            raise CannotCheck(f"pyproject.toml optional dependency group {group} is not a list of strings")
        found.update(requirement_name(item) for item in values)
    return found


def cargo_dependencies(node):
    """Return dependency names in every dependencies table of parsed Cargo TOML."""
    found, stack = set(), [node]
    while stack:
        current = stack.pop()
        if not isinstance(current, dict):
            continue
        for key, value in current.items():
            if key.endswith("dependencies") and isinstance(value, dict):
                for crate, spec in value.items():
                    renamed = spec.get("package") if isinstance(spec, dict) else None
                    found.add(renamed if isinstance(renamed, str) else crate)
            stack.append(value)
    return found


def parse_go_mod(text):
    """Return the module paths in go.mod require directives."""
    found, block = set(), False
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        if block:
            if line == ")":
                block = False
                continue
            fields = line.split()
            if len(fields) < 2:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            found.add(fields[0])
            continue
        if re.fullmatch(r"require\s*\(", line):
            block = True
            continue
        if line.startswith("require"):
            fields = line.split()
            if len(fields) < 3:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            found.add(fields[1])
    if block:
        raise CannotCheck("go.mod require block is not closed")
    return found


def parse_gemfile(text):
    """Return the gem names in simple Gemfile gem lines."""
    found = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"gem\s", stripped):
            found_match = re.match(r"gem\s+['\"]([^'\"]+)['\"]", stripped)
            if not found_match:
                raise CannotCheck(f"Gemfile gem line is not parseable: {stripped[:80]}")
            found.add(found_match.group(1))
    return found


def local_tag(tag):
    """Return an XML tag name without its namespace."""
    return tag.rsplit("}", 1)[-1]


def parse_pom(text):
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


def gradle_package(line):
    """Return group:artifact for one Gradle dependency line, or None when it names no external package."""
    if re.search(r"\b(?:project|files|fileTree)\s*\(", line):
        return None
    mapped = re.search(r"\bgroup\s*:\s*['\"]([^'\"]+)['\"].*\bname\s*:\s*['\"]([^'\"]+)['\"]", line)
    if mapped:
        return f"{mapped.group(1)}:{mapped.group(2)}"
    quoted = re.findall(r"['\"]([^'\"]+)['\"]", line)
    for value in quoted:
        parts = value.split(":")
        if len(parts) >= 2 and all(parts[:2]):
            return f"{parts[0]}:{parts[1]}"
    return None


def parse_gradle(text):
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
            package = gradle_package(line)
            if package:
                found.add(package)
            elif re.match(r"^[A-Za-z]\w*\s+", line) and not line.startswith(("}", "constraints", "exclude")):
                raise CannotCheck(f"build.gradle dependency line is not parseable: {line.strip()[:80]}")
            depth += without_strings(line).count("{") - without_strings(line).count("}")
            if depth <= 0:
                inside = False
    if inside:
        raise CannotCheck("build.gradle dependencies block is not closed")
    return found


def parse_dependencies(path, text):
    """Return the package names a manifest declares, parsed by its own format."""
    kind = manifest_kind(path)
    if kind is None:
        raise CannotCheck(f"{path} is not a dependency manifest")
    if kind == "package.json":
        return parse_package_json(text)
    if kind == "requirements":
        return parse_requirements(text)
    if kind == "pyproject.toml":
        return parse_pyproject(text)
    if kind == "go.mod":
        return parse_go_mod(text)
    if kind == "cargo.toml":
        return cargo_dependencies(parse_toml(text))
    if kind == "gemfile":
        return parse_gemfile(text)
    if kind == "pom.xml":
        return parse_pom(text)
    return parse_gradle(text)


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
    full = os.path.join(repo, *path.split("/"))
    try:
        mode = os.lstat(full).st_mode
    except FileNotFoundError:
        return None
    except OSError as error:
        raise CannotCheck(f"cannot read {path}: {error}") from error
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
        return data.decode("utf-8")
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


def bounded_name(text, name):
    """Return whether text names a package, not merely a longer package-shaped word."""
    start = 0
    while True:
        index = text.find(name, start)
        if index < 0:
            return False
        before = text[index - 1] if index else ""
        after_index = index + len(name)
        after = text[after_index] if after_index < len(text) else ""
        if before not in NAME_CONTINUATION and after not in AFTER_CONTINUATION:
            return True
        start = index + 1


PYTHON_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


def python_name(name):
    """Return the PEP 503 normal form of a Python distribution name."""
    return re.sub(r"[-_.]+", "-", name).casefold()


def python_plan_names(name, text):
    """Return whether a Python distribution name is one whole name-shaped token in the plan text."""
    wanted = python_name(name)
    return any(python_name(found.group()) == wanted for found in PYTHON_NAME.finditer(text))


def plan_names(kind, name, text):
    """Return whether a package of this manifest kind is named in the task's plan text."""
    if kind in ("requirements", "pyproject.toml"):
        return python_plan_names(name, text)
    return bounded_name(text, name)


def added_in_manifest(repo, base, head, path):
    """Return the package names a diff adds in one manifest; raise CannotCheck when it cannot be known."""
    old_data = bytes_at_revision(repo, base, path)
    new_data = bytes_at_revision(repo, head, path) if head else bytes_in_worktree(repo, path)
    if new_data is None:
        return set()
    old_text = text_of(old_data, path) if old_data is not None else ""
    new_text = text_of(new_data, path)
    old = parse_dependencies(path, old_text) if old_data is not None else set()
    new = parse_dependencies(path, new_text)
    return new - old


def check_manifests(repo, base, head, files, plan_text, task):
    """Return (undeclared, cannot_check, checked paths) for dependency manifests in a task diff."""
    kind_files = [path for path in files if manifest_kind(path)]
    if not kind_files:
        return [], [], []
    text = plan_text_for(plan_text, task)
    undeclared, cannot = [], []
    for path in sorted(kind_files):
        try:
            added = added_in_manifest(repo, base, head, path)
        except CannotCheck as error:
            cannot.append((path, str(error)))
            continue
        kind = manifest_kind(path)
        undeclared += [(path, name) for name in sorted(added) if not plan_names(kind, name, text)]
    return undeclared, cannot, sorted(kind_files)
