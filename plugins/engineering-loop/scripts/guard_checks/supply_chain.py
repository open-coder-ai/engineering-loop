"""Supply-chain checks: unpinned actions, install scripts, a lockfile without its manifest."""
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
    except (ValueError, RecursionError):
        return True


def install_script(change):
    """Report an npm install-time script in a package.json, and a package.json that does not parse (not read)."""
    rules, found = data("install_scripts.json"), []
    for file in change:
        if file.new is None or os.path.basename(file.path) not in rules["manifest_names"]:
            continue
        try:
            scripts = json.loads(file.new.lstrip("﻿")).get("scripts", {})
        except (ValueError, AttributeError, RecursionError):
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
