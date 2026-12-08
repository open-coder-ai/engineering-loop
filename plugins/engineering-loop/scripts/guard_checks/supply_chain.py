"""Supply-chain checks: unpinned actions and run-once packages, install scripts, a lockfile without its manifest."""
import fnmatch
import json
import os
import re

from guard_checks.base import Finding, data, finding, split_lines


def commented(prefix):
    """Say whether a line's text before a uses: key holds a YAML comment: a # after a space, outside quotes."""
    quote, index = None, 0
    while index < len(prefix):
        char = prefix[index]
        if quote == '"' and char == "\\" or quote == "'" and prefix[index:index + 2] == "''":
            index += 2  # an escape inside the quotes: \" in double quotes, '' in single ones
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"" and prefix[:index].rstrip()[-1:] in ("", "{", "[", ",", ":", "-"):
            quote = char  # a quote opens a scalar only where one can start, not inside it's
        elif char == "#" and (index == 0 or prefix[index - 1] in " \t"):
            return True
        index += 1
    return False


def unpinned_action(change):
    """Report a uses: ref of a workflow or action file that is not a full commit SHA or an image digest."""
    rules, found = data("actions.json"), []
    uses = re.compile(rules["uses_key"], re.MULTILINE)
    explicit = re.compile(rules["explicit_key"], re.MULTILINE)
    sha, digest = re.compile(rules["sha"]), re.compile(rules["digest"])
    for file in change:
        if file.new is None or not any(fnmatch.fnmatchcase(file.path, glob) for glob in rules["paths"]):
            continue
        text = split_lines(file.new)
        for match in uses.finditer(text):
            value = match.group(1)
            start = text.rfind("\n", 0, match.start(1)) + 1
            if commented(text[start:match.start()]) or value.startswith("./"):
                continue
            docker = value.casefold().startswith("docker://")
            if ":" in value and not docker:
                continue  # a key on the next line, not a ref
            if docker:
                pinned = digest.match(value.partition("@")[2])
            else:
                pinned = "@" in value and sha.match(value.rpartition("@")[2])
            if not pinned:
                number = text.count("\n", 0, match.start(1)) + 1
                found.append(finding("supply-chain/unpinned-action", file, number,
                                     "a uses: ref is not a full commit SHA (an image: not a sha256 digest)",
                                     text.split("\n")[number - 1]))
        for match in explicit.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            found.append(finding("supply-chain/unpinned-action", file, number,
                                 "an explicit '? uses' key is not read; write 'uses: <ref>' with a full commit SHA",
                                 text.split("\n")[number - 1]))
    return found


def unparsable_manifest(file):
    """Say whether a file is a package.json (by name) whose new text does not parse as a JSON object."""
    if file.new is None or os.path.basename(file.path) not in data("install_scripts.json")["manifest_names"]:
        return False
    try:
        return not isinstance(json.loads(file.new.lstrip("\ufeff")), dict)
    except ValueError:
        return True


def install_script(change):
    """Report an npm install-time script in a package.json, and a package.json that does not parse (not read)."""
    rules, found = data("install_scripts.json"), []
    for file in change:
        if file.new is None or os.path.basename(file.path) not in rules["manifest_names"]:
            continue
        try:
            scripts = json.loads(file.new.lstrip("﻿")).get("scripts", {})
        except (ValueError, AttributeError):
            found.append(Finding("supply-chain/install-script", file.path, 1,
                                 "package.json does not parse as JSON, so its install scripts were not read",
                                 "warning", "unparsable"))
            continue
        for name, level in rules["script_levels"].items():
            if isinstance(scripts, dict) and name in scripts:
                number = next((n for n, line in enumerate(file.new.split("\n"), 1) if f'"{name}"' in line), 1)
                found.append(Finding("supply-chain/install-script", file.path, number,
                                     f"a package.json {name} script runs when the package is installed",
                                     level, f"{name}={scripts[name]}"))
    return found


def lockfile_without_manifest(change):
    """Report a lockfile that changed in a folder where none of its manifests changed (needs the whole change)."""
    pairs = data("lockfiles.json")["pairs"]
    touched = {file.path for file in change if file.kind != "unchanged"}
    found = []
    for file in change:
        manifests = pairs.get(os.path.basename(file.path))
        if not manifests or file.kind in ("deleted", "unchanged"):
            continue
        if file.new is not None and file.new == file.old:
            continue
        folder = os.path.dirname(file.path)
        if not any((f"{folder}/{name}" if folder else name) in touched for name in manifests):
            found.append(finding("supply-chain/lockfile-without-manifest", file, 0,
                                 f"the lockfile changed and none of {', '.join(manifests)} did", file.path))
    return found


STOP = set(";&|()`<>")


def words(rest):
    """Return the words of a command's rest of line, quotes removed, up to a shell operator outside quotes."""
    found, word, quote, started = [], "", None, False
    for char in rest:
        if quote:
            if char == quote:
                quote = None
            else:
                word += char
        elif char in "'\"":
            quote, started = char, True
        elif char.isspace() or char in STOP:
            if started or word:
                found.append(word)
            word, started = "", False
            if char in STOP:
                break
        else:
            word += char
    return found + [word] if word or started else found


def packages(runner, rest):
    """Return the package specs a runner's call names, or [] when it runs only what is installed."""
    specs, extra, tokens, index = [], [], words(rest), 0
    while index < len(tokens):
        token = tokens[index]
        name, equals, value = token.partition("=")
        if token == "--":
            specs = specs or tokens[index + 1:index + 2]
            break
        if not token.startswith("-") or token == "-":
            specs = specs or [token]
            break
        if name in runner["local_options"]:
            return []
        if name in runner["package_options"] + runner["extra_options"] + runner["value_options"] and not equals:
            index += 1
            value = tokens[index] if index < len(tokens) else ""
        if name in runner["package_options"]:
            specs.append(value)
        elif name in runner["extra_options"]:
            extra.append(value)
        index += 1
    return specs + extra


def split_spec(spec, ecosystem):
    """Return (name, version) of a package spec; the version is '' when the spec names none."""
    if ecosystem == "npm":
        at = spec.find("@", 1)
        return (spec, "") if at < 0 else (spec[:at], spec[at + 1:])
    found = re.search(data("run_once.json")["versions"][ecosystem]["separator"], spec)
    return (spec, "") if not found else (spec[:found.start()], spec[found.start():].lstrip("=<>~!@ "))


def installed(name, files, rules):
    """Say whether a lockfile or manifest text of the change holds the package name or the package of its bin name."""
    names = {name, rules["bins"].get(name, name)}
    return any(re.search(pattern.replace("{name}", re.escape(each)), text) for base, text in files
               for pattern in rules["installed_patterns"].get(base, []) for each in names)


def unpinned_run_once(change, installed=()):
    """Report a line of a workflow or script that runs a package once by npx, uvx or pipx run with no version or
    @latest; an npm name with no version passes when a lockfile or manifest in the change or in installed (the
    (path, text) of those files at head) holds it."""
    rules, found = data("run_once.json"), []
    calls = [(runner, re.compile(rules["command_start"] + r"\s+".join(map(re.escape, runner["command"].split()))
                                 + r"(?=\s)(.*)$")) for runner in rules["runners"]]
    unpinned = re.compile(rules["unpinned_version"], re.IGNORECASE)
    texts = [(os.path.basename(file.path), file.new) for file in change if file.new is not None]
    texts += [(os.path.basename(path), text) for path, text in installed]
    for file in change:
        if file.new is None or not any(fnmatch.fnmatchcase(file.path, glob) for glob in rules["paths"]):
            continue
        json_file = any(fnmatch.fnmatchcase(file.path, glob) for glob in rules["json_paths"])
        for number, line in enumerate(split_lines(file.new).split("\n"), 1):
            bad, command = [], json_value(line) if json_file else line
            for runner, call in calls:
                for match in call.finditer(command):
                    if not json_file and commented(command[:match.start()]):
                        continue
                    bad += [why for why in (reason(runner, spec, texts, unpinned, rules)
                                            for spec in packages(runner, match.group(1))) if why]
            if bad:
                found.append(finding("supply-chain/unpinned-run-once", file, number, "; ".join(bad), line,
                                     rules["level"]))
    return found


def json_value(line):
    """Return the decoded value of a line that is one JSON "key": "value" pair, else the line as it is."""
    pair = re.match(r'^\s*"(?:[^"\\]|\\.)*"\s*:\s*("(?:[^"\\]|\\.)*")\s*,?\s*$', line)
    try:
        return json.loads(pair.group(1)) if pair else line
    except ValueError:
        return line


def reason(runner, spec, texts, unpinned, rules):
    """Return why a spec is unpinned, or '' when it is pinned, locked or not a registry name this check reads."""
    if not spec or "$" in spec or "{" in spec:
        return ""
    ecosystem = runner["ecosystem"]
    name, version = split_spec(spec, ecosystem)
    if not re.match(rules["versions"][ecosystem]["name"], name, re.IGNORECASE) or not unpinned.match(version):
        return ""
    if not version and installed(name, [(base, text) for base, text in texts if base in runner["installed_by"]], rules):
        return ""
    return f"{runner['command']} runs {name} " + ("with @latest" if version else "with no version")
