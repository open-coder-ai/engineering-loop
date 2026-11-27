"""Checks for the supply chain: unpinned actions, install scripts and a lockfile changed without its manifest."""
import fnmatch
import json
import os
import re

from guard_checks.base import Finding, data, finding, lines_of


def unpinned_action(change):
    """Report a uses: line of a workflow or action file whose ref is not a full commit SHA or an image digest."""
    rules, found = data("actions.json"), []
    uses = re.compile(rules["uses_line"])
    sha, digest = re.compile(rules["sha"]), re.compile(rules["digest"])
    for file in change:
        if file.new is None or not any(fnmatch.fnmatchcase(file.path, glob) for glob in rules["paths"]):
            continue
        for number, line in lines_of(file.new):
            match = uses.match(line)
            if not match or match.group(1).startswith("./"):
                continue
            value = match.group(1)
            if value.startswith("docker://"):
                pinned = digest.match(value.partition("@")[2])
            else:
                pinned = "@" in value and sha.match(value.rpartition("@")[2])
            if not pinned:
                found.append(finding("supply-chain/unpinned-action", file, number,
                                     "a uses: ref is not a full commit SHA (an image: not a sha256 digest)", line))
    return found


def install_script(change):
    """Report a preinstall, install or postinstall script in a package.json."""
    rules, found = data("install_scripts.json"), []
    for file in change:
        if file.new is None or os.path.basename(file.path) not in rules["manifest_names"]:
            continue
        try:
            scripts = json.loads(file.new).get("scripts", {})
        except (ValueError, AttributeError):
            continue
        for name in rules["script_names"]:
            if isinstance(scripts, dict) and name in scripts:
                number = next((n for n, line in lines_of(file.new) if f'"{name}"' in line), 1)
                found.append(Finding("supply-chain/install-script", file.path, number,
                                     f"a package.json {name} script runs on every machine that installs it",
                                     "blocker", f"{name}={scripts[name]}"))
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
