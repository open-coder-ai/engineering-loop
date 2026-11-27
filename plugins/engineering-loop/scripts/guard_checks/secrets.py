"""Checks for secrets: a secret-shaped value on an added line, a fixture marker used, and a secret-named file."""
import loop_gate
from loop_md import stop

from guard_checks.base import compiled, data, finding, is_test_path, lines_of


def marked_lines(file):
    """Return the set of line numbers a fixture marker covers in a test file: the marked line, or every line."""
    marks = data("fixtures.json")
    if file.new is None or not is_test_path(file.path):
        return set(), []
    numbered = lines_of(file.new)
    top = marks["file_marker_lines"]
    used = [number for number, line in numbered if number <= top and marks["file_marker"] in line]
    if used:
        return {number for number, _ in numbered}, used
    used = [number for number, line in numbered if marks["line_marker"] in line]
    return set(used), used


def secret_pattern(change):
    """Report a secret-shaped value on a line, unless a fixture marker in a test file covers the line."""
    pattern, limit = compiled("secret_patterns.json"), data("secret_patterns.json")["max_line"]
    found = []
    for file in change:
        if file.new is None:
            continue
        covered, _ = marked_lines(file)
        for number, line in lines_of(file.new):
            if number in covered:
                continue
            for start in range(0, max(len(line), 1), limit - 256):
                if pattern.search(line[start:start + limit]):
                    found.append(finding("secrets/credential-pattern", file, number,
                                         "a secret-shaped value is added", line))
                    break
    return found


def fixture_marker_used(change):
    """Report, as a note, each line that marks a made-up value as a test fixture, so a reviewer sees the claim."""
    found = []
    for file in change:
        numbered = dict(lines_of(file.new)) if file.new is not None else {}
        found += [finding("secrets/fixture-marker-used", file, number,
                          "this line is marked as a test fixture and is not scanned for secrets", numbered[number],
                          "minor") for number in marked_lines(file)[1]]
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
