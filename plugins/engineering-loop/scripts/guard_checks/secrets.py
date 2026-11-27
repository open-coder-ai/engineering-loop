"""Checks for secrets: a secret-shaped value on an added line, and a secret-named file."""
import loop_gate
from loop_md import stop

from guard_checks.base import compiled, data, finding, lines_of


def secret_pattern(change):
    """Report a secret-shaped value on a line, unless the line or its file is marked as a test fixture."""
    marks, found = data("fixtures.json"), []
    pattern, limit = compiled("secret_patterns.json"), data("secret_patterns.json")["max_line"]
    for file in change:
        if file.new is None:
            continue
        head = "\n".join(file.new.split("\n")[: marks["file_marker_lines"]])
        if marks["file_marker"] in head:
            continue
        for number, line in lines_of(file.new):
            if marks["line_marker"] in line:
                continue
            for start in range(0, max(len(line), 1), limit - 256):
                if pattern.search(line[start:start + limit]):
                    found.append(finding("secrets/credential-pattern", file, number,
                                         "a secret-shaped value is added", line))
                    break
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
