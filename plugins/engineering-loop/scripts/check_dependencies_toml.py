"""Read the dependency names of pyproject.toml and Cargo.toml."""
import json
import re

from check_dependencies_names import (
    MAX_TOML_DEPTH,
    CannotCheck,
    NotChecked,
    note_section,
    shown,
)
from check_dependencies_requirements import (
    direct_requirement,
    requirement_name,
    table_source,
)

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None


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
            sources[renamed if isinstance(renamed, str) else name] = table_source(spec)
    return found


DEPENDENCY_SECTION = re.compile(
    r"dependenc|requires(?!-python)|override|constraint|patch|replace|source|index|before-(?:build|all|test)",
    re.IGNORECASE)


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


UV_SOURCE_KEYS = ("find-links", "index-url", "extra-index-url")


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
    for key in UV_SOURCE_KEYS if isinstance(uv, dict) else ():
        if key in uv:
            note_section(notes, path, f"package source option tool.uv.{key} = {shown(json.dumps(uv[key]), 120)}")
    pdm = tool.get("pdm", {})
    if isinstance(pdm, dict) and "dev-dependencies" in pdm:
        pdm_dev = pdm["dev-dependencies"]
        if isinstance(pdm_dev, dict):
            read.add("tool.pdm.dev-dependencies")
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
