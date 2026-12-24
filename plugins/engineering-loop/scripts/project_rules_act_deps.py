"""Say which runtime dependencies an edit or a package command adds to the root manifests."""
import json
import os
import re

import project_rules_act as act

PYTHON = ("pyproject.toml", "requirements.txt")
ECOSYSTEMS = {"package.json": "npm", "pyproject.toml": "python", "requirements.txt": "python", "Cargo.toml": "cargo",
              "go.mod": "go"}
REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
LOCAL = ("workspace:", "file:", "link:")
MAX_BYTES = 512 * 1024
# program: (ecosystem, manifest, verbs, flags after which the command adds no runtime dependency here)
TOOLS = {
    "npm": ("npm", "package.json", ("install", "i", "add"), ("-D", "--save-dev", "-g", "--global", "--no-save",
            "--save-peer", "--dry-run", "--prefix", "-C", "-w", "--workspace", "--location", "-h", "--help")),
    "pnpm": ("npm", "package.json", ("add",), ("-D", "--save-dev", "-g", "--global", "--save-peer", "--filter", "-F",
             "-C", "--dir", "-h", "--help")),
    "yarn": ("npm", "package.json", ("add",), ("-D", "--dev", "-P", "--peer", "--cwd", "-h", "--help")),
    "bun": ("npm", "package.json", ("add", "install", "i"), ("-d", "-D", "--dev", "-g", "--global", "--peer",
            "--cwd", "--dry-run", "-h", "--help")),
    "uv": ("python", "pyproject.toml", ("add",), ("--dev", "--group", "--optional", "--script", "--project",
           "--package", "--directory", "-r", "--requirements", "-h", "--help")),
    "poetry": ("python", "pyproject.toml", ("add",), ("--group", "-G", "--dev", "-D", "--optional", "-C",
               "--directory", "-P", "--project", "--dry-run", "-h", "--help")),
    "cargo": ("cargo", "Cargo.toml", ("add",), ("--dev", "--build", "--optional", "--path", "--manifest-path", "-p",
              "--package", "--dry-run", "-n", "-h", "--help")),
}


def normal(eco, name):
    """Return a package name as its ecosystem compares it."""
    return re.sub(r"[-_.]+", "-", name).lower() if eco == "python" else name


def toml(text):
    """Return a TOML file's tables, or raise when this Python cannot read it."""
    from check_dependencies_toml import parse_toml
    return parse_toml(text)


def declared(manifest, text, every=False):
    """Return the runtime dependencies a manifest declares (every: development ones too, for npm)."""
    eco, found = ECOSYSTEMS[manifest], []
    if manifest == "package.json":
        data = json.loads(text or "{}")
        sections = ["dependencies", "optionalDependencies"] + (["devDependencies", "peerDependencies"] if every else [])
        found = [name for section in sections for name, spec in (data.get(section) or {}).items()
                 if not str(spec).startswith(LOCAL)]
    elif manifest == "requirements.txt":
        lines = [line for line in text.splitlines() if not line.strip().startswith(("-", "#", ".", "/"))]
        found = [match[1] for match in map(REQUIREMENT.match, lines) if match]
    elif manifest == "go.mod":
        block = re.sub(r"(?m)^\s*require\s*\(\s*$([\s\S]*?)^\s*\)", lambda held: "".join(
            f"require {line.strip()}\n" for line in held[1].splitlines() if line.strip()), text)
        found = [match[1] for line in block.splitlines() if "// indirect" not in line
                 for match in [re.match(r"\s*require\s+([\w.\-/~]+)\s+v", line)] if match]
    elif manifest == "pyproject.toml":
        data = toml(text)
        found = [match[1] for match in map(REQUIREMENT.match, data.get("project", {}).get("dependencies", [])) if match]
        table = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
        found += [name for name, spec in table.items()
                  if name != "python" and not (isinstance(spec, dict) and "path" in spec)]
    else:
        data = toml(text)
        tables = [data] + list(data.get("target", {}).values())
        found = [name for table in tables for name, spec in table.get("dependencies", {}).items()
                 if not (isinstance(spec, dict) and ({"path", "workspace"} & set(spec)))]
    return {normal(eco, name) for name in found}


def contents(root, manifest):
    """Return a root manifest's text, "" when there is none."""
    try:
        with open(os.path.join(root, manifest), encoding="utf-8-sig") as handle:
            return handle.read(MAX_BYTES)
    except FileNotFoundError:
        return ""


def held(root, eco, every=False):
    """Return what the ecosystem's root manifests declare now."""
    found = set()
    for manifest in (name for name, kind in ECOSYSTEMS.items() if kind == eco):
        found |= declared(manifest, contents(root, manifest), every) if contents(root, manifest) else set()
    return found


def covered(rule, eco):
    """Say whether the rule speaks of this ecosystem: a sentence about Python's library is about Python."""
    return eco == "python" or "python" not in rule["sentence"].lower()


def changed(tool, data, before):
    """Return the text an Edit, MultiEdit or Write leaves in the file."""
    if tool == "Write":
        return data.get("content", "")
    for one in data.get("edits") or [data]:
        old, new = one.get("old_string", ""), one.get("new_string", "")
        if not old or old not in before:
            return before
        before = before.replace(old, new) if one.get("replace_all") else before.replace(old, new, 1)
    return before


def edited(tool, data, root, name, rule):
    """Return the dependencies an edit of a root manifest adds."""
    eco = ECOSYSTEMS.get(name)
    if not eco or not covered(rule, eco):
        return []
    try:
        after = changed(tool, data, contents(root, name))
        return sorted(declared(name, after) - held(root, eco))
    except Exception:  # noqa: BLE001 - a manifest that does not parse is a doubt, and a doubt is silence
        return []


def named(eco, word):
    """Return the package a word of an install command names, or None for a path, an address or a variable."""
    if word.startswith((".", "/", "~", "-")) or "$" in word or "`" in word or ":" in word:
        return None
    if eco == "npm":
        found = re.fullmatch(r"(@[\w.-]+/[\w.-]+|[A-Za-z0-9_][\w.-]*)(?:@[^/]*)?", word)
    elif eco == "cargo":
        found = re.fullmatch(r"([A-Za-z0-9_][\w-]*)(?:@.*)?", word)
    else:
        found = re.fullmatch(r"([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?(?:[<>=!~@^].*)?", word)
    return normal(eco, found[1]) if found else None


def commanded(program, args, root, rules):
    """Return the hit of a package command that adds a runtime dependency the project does not have."""
    wanted = [rule for rule in rules if rule["kind"] == "deps"]
    if not wanted or program not in TOOLS:
        return []
    eco, _, verbs, barred = TOOLS[program]
    words = [word for word in args if not word.startswith("-")]
    flags = {word.partition("=")[0] for word in args if word.startswith("-")}
    if not words or words[0] not in verbs or flags & set(barred) or not covered(wanted[0], eco):
        return []
    try:
        have = held(root, eco, every=eco == "npm")
    except Exception:  # noqa: BLE001 - a manifest that does not parse is a doubt, and a doubt is silence
        return []
    added = [name for name in (named(eco, word) for word in words[1:]) if name and name not in have]
    return [act.hit(wanted[0], "new dependency " + ", ".join(added), added[0])] if added else []
