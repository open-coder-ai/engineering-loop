"""Checks for secrets: a secret-shaped value on an added line, a fixture marker used, and a secret-named file."""
import fnmatch
import os
import re

import loop_gate
from loop_md import stop

from guard_checks.base import compiled, data, finding, lines_of


def is_test_file(path):
    """Say whether a path is a test file for the fixture marker (never a secret-named file; see fixtures.json)."""
    rules, parts = data("fixtures.json"), path.split("/")
    try:
        if loop_gate.secret_paths([path]):
            return False
    except loop_gate.CannotCheck as error:
        stop(str(error))
    top = len(parts) > 1 and parts[0] in rules["top_dirs"]
    if os.path.splitext(parts[-1].lower())[1] in rules["never_outside_top_dirs"] and not top:
        return False
    return top or any(part in rules["nested_dirs"] for part in parts[:-1]) or any(
        fnmatch.fnmatchcase(parts[-1], glob) for glob in rules["name_globs"])


def file_marked(file):
    """Say whether a test file's new text holds the file marker in its first lines (it then covers every line)."""
    marks = data("fixtures.json")
    return file.new is not None and is_test_file(file.path) and any(
        number <= marks["file_marker_lines"] and marks["file_marker"] in line for number, line in lines_of(file.new))


def marked_lines(file):
    """Return (the line numbers a fixture marker covers, the marker lines) for a test file, else two empty lists."""
    marks = data("fixtures.json")
    if file.new is None or not is_test_file(file.path):
        return set(), []
    numbered = lines_of(file.new)
    top = marks["file_marker_lines"]
    used = [number for number, line in numbered if number <= top and marks["file_marker"] in line]
    if used:
        return {number for number, _ in numbered}, used
    used = [number for number, line in numbered if marks["line_marker"] in line]
    return set(used), used


def secret_lines(file):
    """Return the (number, line) pairs of a file's new text that hold a secret-shaped value, marked or not."""
    pattern, rules = compiled("secret_patterns.json"), data("secret_patterns.json")
    limit, quick, memo, found = rules["max_line"], re.compile(rules["prefilter"]), {}, []
    for number, line in lines_of(file.new) if file.new is not None else []:
        if not quick.search(line):
            continue
        if line not in memo:
            memo[line] = any(pattern.search(line[start:start + limit]) for start in range(0, len(line), limit - 256))
        if memo[line]:
            found.append((number, line))
    return found


def secret_pattern(change):
    """Report a secret-shaped value on a line, unless a fixture marker in a test file covers the line."""
    found = []
    for file in change:
        covered = marked_lines(file)[0]
        found += [finding("secrets/credential-pattern", file, number, "a secret-shaped value is added", line)
                  for number, line in secret_lines(file) if number not in covered]
    return found


def fixture_marker_used(change):
    """Report, as a warning, each line that marks a made-up value as a test fixture, so a reviewer sees the claim.

    A file marker covers lines added after it too: where the file already held one before, each secret-shaped line it
    covers is also reported on its own line, so a secret added later under an old marker is a new finding. Where the
    marker is new, its own finding already shows the whole file.
    """
    found = []
    for file in change:
        numbered = dict(lines_of(file.new)) if file.new is not None else {}
        covered, used = marked_lines(file)
        found += [finding("secrets/fixture-marker-used", file, number,
                          "this line is marked as a test fixture and is not scanned for secrets", numbered[number],
                          "warning") for number in used]
        if file_marked(file._replace(new=file.old)):
            found += [finding("secrets/fixture-marker-used", file, number, "a secret-shaped value on this line is "
                              "not reported: the file's fixture marker covers it", line, "warning")
                      for number, line in secret_lines(file) if number in covered and number not in used]
    return found


def secret_file_name(change):
    """Report a file added, or renamed to a name, that secret_files.json lists (one list, the gate's)."""
    found = []
    for file in change:
        if file.kind not in ("added", "renamed"):
            continue
        try:
            named = loop_gate.secret_paths([file.path]) and not (
                file.old_path and loop_gate.secret_paths([file.old_path]))
        except loop_gate.CannotCheck as error:
            stop(str(error))
        if named:
            found.append(finding("secrets/secret-file-name", file, 0,
                                 "a file with a secret-like name is added", file.path))
    return found
