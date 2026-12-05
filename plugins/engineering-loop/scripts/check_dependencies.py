"""Compare packages added in dependency manifests with the packages a task's plan entry names."""
import json
import os
import posixpath
import re
import stat
from bisect import bisect_right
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
MAX_TOML_KEY_PARTS = 128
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


def local_requirement(line):
    """Return whether a requirement line is a local path rather than a distribution name."""
    return (line in (".", "..") or bool(re.fullmatch(r"\.\.?\[[^\]]+\]", line))
            or line.startswith(("./", "../", "/", "~/")) or bool(re.match(r"[A-Za-z]:[\\/]", line)))


def parse_requirements(text, notes=None):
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
        found.add(requirement_name(requirement))
    return found


def toml_key_depth_check(text):
    """Refuse a TOML table key whose depth is over the parser's size cap."""
    for line in text.splitlines():
        parts = toml_table_parts(line)
        if parts and len(parts) > MAX_TOML_KEY_PARTS:
            raise CannotCheck(f"TOML table key is over {MAX_TOML_KEY_PARTS} parts")


def parse_toml(text):
    """Parse TOML where the standard library has tomllib, turning its failures into CannotCheck."""
    toml_key_depth_check(text)
    if tomllib is None:
        raise CannotCheck("tomllib is not in this Python's standard library")
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        raise CannotCheck(f"not valid TOML: {error}") from error


def toml_without_comment(line):
    """Return one TOML line up to a comment marker outside a quoted string."""
    quote, escaped = None, False
    for index, char in enumerate(line):
        if quote == '"':
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif quote == "'":
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#":
            return line[:index]
    return line


def toml_continuation_end(text, index):
    """Return the position after a TOML multiline line-ending backslash, or None."""
    cursor = index + 1
    while cursor < len(text) and text[cursor] in " \t":
        cursor += 1
    if cursor >= len(text) or text[cursor] not in "\r\n":
        return None
    if text[cursor] == "\r" and cursor + 1 < len(text) and text[cursor + 1] == "\n":
        cursor += 2
    else:
        cursor += 1
    while cursor < len(text) and text[cursor] in " \t\r\n":
        cursor += 1
    return cursor


def parse_toml_string(text, position):
    """Parse one TOML basic or literal string, returning (value, position after it)."""
    if position >= len(text) or text[position] not in "'\"":
        raise CannotCheck("TOML string is missing")
    quote = text[position]
    triple = text.startswith(quote * 3, position)
    index = position + (3 if triple else 1)
    if triple and text.startswith("\r\n", index):
        index += 2
    elif triple and index < len(text) and text[index] == "\n":
        index += 1
    out = []
    escapes = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}
    while index < len(text):
        if triple and text.startswith(quote * 3, index):
            return "".join(out), index + 3
        char = text[index]
        if not triple and char == quote:
            return "".join(out), index + 1
        if not triple and char in "\r\n":
            raise CannotCheck("TOML string is not closed on its line")
        if quote == '"' and char == "\\":
            if triple:
                continuation = toml_continuation_end(text, index)
                if continuation is not None:
                    index = continuation
                    continue
            index += 1
            if index >= len(text):
                break
            escape = text[index]
            if escape in escapes:
                out.append(escapes[escape])
                index += 1
                continue
            if escape in ("u", "U"):
                length = 4 if escape == "u" else 8
                digits = text[index + 1:index + 1 + length]
                if len(digits) != length or not re.fullmatch(r"[0-9A-Fa-f]+", digits):
                    raise CannotCheck("TOML unicode escape is not valid")
                try:
                    out.append(chr(int(digits, 16)))
                except ValueError as error:
                    raise CannotCheck("TOML unicode escape is not a scalar") from error
                index += 1 + length
                continue
            raise CannotCheck(f"TOML string escape is not valid: \\{escape}")
        out.append(char)
        index += 1
    raise CannotCheck("TOML string is not closed")


def scan_toml_container(text, position):
    """Return the position after a bracketed TOML array or inline table."""
    pairs, stack, index = {"[": "]", "{": "}"}, [], position
    while index < len(text):
        char = text[index]
        if char in "'\"":
            _, index = parse_toml_string(text, index)
            continue
        if char == "#":
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline + 1
            continue
        if char in pairs:
            stack.append(pairs[char])
        elif char in "]}":
            if not stack or stack.pop() != char:
                raise CannotCheck("TOML array or inline table closes the wrong bracket")
            if not stack:
                return index + 1
        index += 1
    raise CannotCheck("TOML array or inline table is not closed")


def skip_toml_space(text, position):
    """Skip TOML whitespace and comments inside an array."""
    while position < len(text):
        if text[position] in " \t\r\n":
            position += 1
        elif text[position] == "#":
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline + 1
        else:
            break
    return position


def parse_toml_array(text):
    """Return ('string', value) and ('table', source) entries of a TOML array."""
    position = skip_toml_space(text, 0)
    if position >= len(text) or text[position] != "[":
        raise CannotCheck("TOML dependency value is not an array")
    items, position = [], position + 1
    while True:
        position = skip_toml_space(text, position)
        if position >= len(text):
            raise CannotCheck("TOML dependency array is not closed")
        if text[position] == "]":
            return items
        if text[position] in "'\"":
            value, position = parse_toml_string(text, position)
            items.append(("string", value))
        elif text[position] == "{":
            end = scan_toml_container(text, position)
            items.append(("table", text[position:end]))
            position = end
        else:
            raise CannotCheck("TOML dependency array holds a non-string shape")
        position = skip_toml_space(text, position)
        if position < len(text) and text[position] == ",":
            position += 1
            continue
        if position < len(text) and text[position] == "]":
            return items
        raise CannotCheck("TOML dependency array entries are not separated by commas")


def read_toml_key_at(text, position):
    """Read one bare or quoted TOML key segment, returning (key, position after it)."""
    while position < len(text) and text[position] in " \t":
        position += 1
    if position < len(text) and text[position] in "'\"":
        return parse_toml_string(text, position)
    match = TOML_BARE_KEY.match(text, position)
    if not match:
        raise CannotCheck("TOML key is not parseable")
    return match.group(), match.end()


def toml_key_parts(text):
    """Return the segments of a dotted TOML key, or None when its shape is not a key."""
    parts, position = [], 0
    try:
        while True:
            while position < len(text) and text[position] in " \t":
                position += 1
            if position >= len(text):
                return None
            key, position = read_toml_key_at(text, position)
            parts.append(key)
            while position < len(text) and text[position] in " \t":
                position += 1
            if position == len(text):
                return parts
            if text[position] != ".":
                return None
            position += 1
    except CannotCheck:
        return None


def toml_table_parts(line):
    """Return the dotted key of a TOML table header, None for another line, [] for a table array."""
    clean = toml_without_comment(line).strip()
    if not clean.startswith("["):
        return None
    if clean.startswith("[["):
        return []
    if not clean.endswith("]"):
        return None
    return toml_key_parts(clean[1:-1])


def read_dependency_assignment(line):
    """Read a possibly dotted key and '=', returning (key segments, value column)."""
    parts = []
    key, position = read_toml_key_at(line, 0)
    parts.append(key)
    while True:
        while position < len(line) and line[position] in " \t":
            position += 1
        if position < len(line) and line[position] == ".":
            key, position = read_toml_key_at(line, position + 1)
            parts.append(key)
            continue
        if position >= len(line) or line[position] != "=":
            raise CannotCheck("TOML dependency table line is not a key-value assignment")
        return parts, position + 1


def scan_toml_value(text, position):
    """Return the end position of one TOML value, validating only the shape the scanner reads."""
    while position < len(text) and text[position] in " \t":
        position += 1
    if position >= len(text) or text[position] in "\r\n":
        raise CannotCheck("TOML dependency value is missing")
    if text[position] in "'\"":
        end = parse_toml_string(text, position)[1]
    elif text[position] in "[{":
        end = scan_toml_container(text, position)
    else:
        newline = text.find("\n", position)
        end = len(text) if newline < 0 else newline
        if not text[position:end].split("#", 1)[0].strip():
            raise CannotCheck("TOML dependency value is missing")
        return end
    newline = text.find("\n", end)
    tail = text[end:] if newline < 0 else text[end:newline]
    if tail.split("#", 1)[0].strip():
        raise CannotCheck("TOML dependency value has trailing text")
    return end


def scan_inline_value(text, position):
    """Return the end of one value inside an inline table."""
    while position < len(text) and text[position] in " \t":
        position += 1
    if position < len(text) and text[position] in "'\"":
        return parse_toml_string(text, position)[1]
    if position < len(text) and text[position] in "[{":
        return scan_toml_container(text, position)
    end = position
    while end < len(text) and text[end] not in ",}":
        end += 1
    return end


def inline_table_string(text, wanted):
    """Return a string entry of a small TOML inline table, or None when absent or not a string."""
    position = skip_toml_space(text, 0)
    if position >= len(text) or text[position] != "{":
        return None
    position += 1
    while position < len(text):
        position = skip_toml_space(text, position)
        if position < len(text) and text[position] == "}":
            return None
        key, position = read_toml_key_at(text, position)
        while position < len(text) and text[position] in " \t":
            position += 1
        if position >= len(text) or text[position] != "=":
            return None
        value_at = skip_toml_space(text, position + 1)
        end = scan_inline_value(text, value_at)
        if key == wanted:
            if value_at < len(text) and text[value_at] in "'\"":
                return parse_toml_string(text, value_at)[0]
            return None
        position = skip_toml_space(text, end)
        if position < len(text) and text[position] == ",":
            position += 1
            continue
        return None
    return None


def include_group_table(text):
    """Return whether a dependency-groups inline table is an include-group entry."""
    return inline_table_string(text, "include-group") is not None


def dependency_array_names(value, context, allow_includes):
    """Return requirement names in a parsed dependency array."""
    found = set()
    for kind, item in parse_toml_array(value):
        if kind == "string":
            found.add(requirement_name(item))
        elif not allow_includes or not include_group_table(item):
            raise CannotCheck(f"{context} holds a non-string dependency")
    return found


def dependency_list_names(entries, context, allow_includes=False):
    """Return requirement names in a tomllib dependency list."""
    if not isinstance(entries, list):
        raise CannotCheck(f"{context} is not a list")
    found = set()
    for item in entries:
        if isinstance(item, str):
            found.add(requirement_name(item))
        elif not allow_includes or not isinstance(item, dict) or set(item) != {"include-group"}:
            raise CannotCheck(f"{context} holds a non-string dependency")
    return found


def keyed_dependency_names(table, context, cargo=False):
    """Return dependency keys in a parsed keyed dependency table, with a Cargo package rename honored."""
    if not isinstance(table, dict):
        raise CannotCheck(f"{context} is not a table")
    found = set()
    for name, spec in table.items():
        renamed = spec.get("package") if cargo and isinstance(spec, dict) else None
        found.add(renamed if isinstance(renamed, str) else name)
    return found


def toml_target(kind, parts):
    """Return the dependency-table role of a TOML table key, or None outside those tables."""
    if kind == "pyproject.toml":
        if parts == ["project"]:
            return "project"
        if parts == ["project", "optional-dependencies"]:
            return "optional"
        if parts == ["dependency-groups"]:
            return "groups"
        if parts == ["tool", "poetry", "dependencies"]:
            return "poetry-root"
        if len(parts) >= 5 and parts[:3] == ["tool", "poetry", "group"] and parts[-1] == "dependencies":
            return "poetry"
        return None
    keyed = (["dependencies"], ["dev-dependencies"], ["build-dependencies"], ["workspace", "dependencies"])
    dependency_keys = ("dependencies", "dev-dependencies", "build-dependencies")
    if parts in keyed or (len(parts) >= 3 and parts[0] == "target" and parts[-1] in dependency_keys):
        return "cargo"
    return None


def fallback_toml_dependencies(kind, text):
    """Return dependency names using the small line parser for Python versions without tomllib."""
    toml_key_depth_check(text)
    lines = text.splitlines(keepends=True)
    offsets, total = [], 0
    for line in lines:
        offsets.append(total)
        total += len(line)
    found, current, index, pending_spec = set(), None, 0, None
    while index < len(lines):
        line = lines[index].rstrip("\r\n")
        parts = toml_table_parts(line)
        if parts is not None:
            if current == "cargo-spec" and pending_spec:
                found.add(pending_spec)
            pending_spec = None
            current = toml_target(kind, parts) if parts else None
            if current is None and parts and kind == "cargo.toml" and toml_target(kind, parts[:-1]) == "cargo":
                current, pending_spec = "cargo-spec", parts[-1]
            index += 1
            continue
        if not line.strip() or line.lstrip().startswith("#") or current is None:
            index += 1
            continue
        keys, column = read_dependency_assignment(line)
        start = offsets[index] + column
        end = scan_toml_value(text, start)
        value = text[start:end]
        if current == "project":
            if keys == ["dependencies"]:
                found.update(dependency_array_names(value, "pyproject.toml project.dependencies", False))
            elif len(keys) == 2 and keys[0] == "optional-dependencies":
                found.update(dependency_array_names(value, "pyproject.toml optional dependencies", False))
        elif current == "optional" or current == "groups":
            if len(keys) != 1:
                raise CannotCheck("a dotted TOML key makes this dependency group a nested table")
            found.update(dependency_array_names(
                value, "pyproject.toml dependency groups", current == "groups"))
        elif current == "poetry-root":
            if keys[0].lower() != "python":
                found.add(keys[0])
        elif current == "poetry":
            found.add(keys[0])
        elif current == "cargo":
            found.add(inline_table_string(value, "package") or keys[0])
        elif current == "cargo-spec" and keys == ["package"]:
            position = skip_toml_space(value, 0)
            pending_spec, position = parse_toml_string(value, position)
            if skip_toml_space(value, position) != len(value):
                raise CannotCheck("Cargo package rename has trailing text")
        index = bisect_right(offsets, end)
    if current == "cargo-spec" and pending_spec:
        found.add(pending_spec)
    return found


def parse_pyproject(text):
    """Return the package names in pyproject.toml dependency tables."""
    if tomllib is None:
        return fallback_toml_dependencies("pyproject.toml", text)
    data = parse_toml(text)
    found = set()
    project = data.get("project", {})
    if not isinstance(project, dict):
        raise CannotCheck("pyproject.toml project is not a table")
    found.update(dependency_list_names(
        project.get("dependencies", []), "pyproject.toml project.dependencies"))
    optional = project.get("optional-dependencies", {})
    if not isinstance(optional, dict):
        raise CannotCheck("pyproject.toml project.optional-dependencies is not a table")
    for group, values in optional.items():
        found.update(dependency_list_names(values, f"pyproject.toml optional dependency group {group}"))
    groups = data.get("dependency-groups", {})
    if not isinstance(groups, dict):
        raise CannotCheck("pyproject.toml dependency-groups is not a table")
    for group, values in groups.items():
        found.update(dependency_list_names(values, f"pyproject.toml dependency group {group}", True))
    tool = data.get("tool", {})
    poetry = tool.get("poetry", {}) if isinstance(tool, dict) else {}
    if isinstance(poetry, dict):
        if "dependencies" in poetry:
            for name in keyed_dependency_names(poetry["dependencies"], "tool.poetry.dependencies"):
                if name.lower() != "python":
                    found.add(name)
        poetry_groups = poetry.get("group", {})
        if isinstance(poetry_groups, dict):
            for group in poetry_groups.values():
                if isinstance(group, dict) and "dependencies" in group:
                    for name in keyed_dependency_names(group["dependencies"], "tool.poetry.group dependencies"):
                        found.add(name)
    return found


def cargo_dependencies(data):
    """Return dependency names in the Cargo dependency tables of parsed TOML."""
    found = set()
    for key in ("dependencies", "dev-dependencies", "build-dependencies"):
        if key in data:
            found.update(keyed_dependency_names(data[key], key, cargo=True))
    workspace = data.get("workspace", {})
    if isinstance(workspace, dict) and "dependencies" in workspace:
        found.update(keyed_dependency_names(workspace["dependencies"], "workspace.dependencies", cargo=True))
    targets = data.get("target", {})
    if isinstance(targets, dict):
        for target in targets.values():
            if not isinstance(target, dict):
                continue
            for key in ("dependencies", "dev-dependencies", "build-dependencies"):
                if key in target:
                    found.update(keyed_dependency_names(target[key], f"target {key}", cargo=True))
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


def parse_gemfile(text, notes=None):
    """Return the gem names in statically named Gemfile gem lines."""
    found = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"gem(?:\s|\()", stripped):
            found_match = re.match(r"gem(?:\s*\(|\s+)\s*['\"]([^'\"]+)['\"]", stripped)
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
        return parse_requirements(text, notes)
    if kind == "pyproject.toml":
        return parse_pyproject(text)
    if kind == "go.mod":
        return parse_go_mod(text)
    if kind == "cargo.toml":
        return fallback_toml_dependencies(kind, text) if tomllib is None else cargo_dependencies(parse_toml(text))
    if kind == "gemfile":
        return parse_gemfile(text, notes)
    if kind == "pom.xml":
        return parse_pom(text)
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


TOML_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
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
    kind_files = [path for path in files if manifest_kind(path) and not is_test(path)]
    if not kind_files:
        return [], [], [], []
    text = plan_text_for(plan_text, task)
    undeclared, cannot, checked, notes = [], [], [], []
    total_bytes, attempted, limited = 0, 0, False
    for path in sorted(kind_files):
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
        except CannotCheck as error:
            cannot.append((path, str(error)))
            continue
        kind = manifest_kind(path)
        undeclared += [(path, name) for name in sorted(added) if not plan_names(kind, name, text)]
    return undeclared, cannot, checked, list(dict.fromkeys(notes))
