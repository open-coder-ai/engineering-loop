"""Read the dependency names, specs and sections of package.json."""
import json
import re

from check_dependencies_names import MAX_JSON_DEPTH, CannotCheck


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


RUNTIME_SECTIONS = ("dependencies", "optionalDependencies")


def package_json_sections(text):
    """Return {name: sections} the plain dependency sections of package.json put each name in."""
    data = parse_json(text)
    found = {}
    for key in PACKAGE_JSON_SECTIONS if isinstance(data, dict) else ():
        if isinstance(data.get(key), dict):
            for name in data[key]:
                found.setdefault(name, set()).add(key)
    return found


def bundled_names(text):
    """Return the names package.json bundles: a list, or True for all of its dependencies."""
    data = parse_json(text)
    bundled = {}
    for key in ("bundleDependencies", "bundledDependencies"):
        if isinstance(data, dict) and isinstance(data.get(key), (list, bool)):
            bundled[key] = data[key]
    names = {name for value in bundled.values() if isinstance(value, list) for name in value if isinstance(name, str)}
    return names | ({"*"} if True in bundled.values() else set())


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
