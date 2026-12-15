"""The form of verify.md against spec.md: its header, its rows, the files they name and the project rules."""
import collections
import os
import re

import check_tests_locked
import loop_paths
from loop_md import copies_wording, requirement_rows, section, table_rows
from verify_record_base import COMMAND, FILE, MAX_ROWS, RESULTS, TEST_FOLDERS, TooManyRows, header, quoted, read
from verify_record_git import tracked_index
from verify_record_ran import ran_verdict
from verify_record_table import rows


def looks_like_test(path):
    """Say whether a tracked path is named like a test: a test folder, or test or spec in the file's name."""
    path = path.lower().replace("\\", "/")
    base = path.rsplit("/", 1)[-1]
    return (any(part in TEST_FOLDERS for part in path.split("/")[:-1])
            or bool(re.search(r"^tests?[_.-]|[_.-]tests?\.|\.spec\.|[_.-]spec\.|tests?\.\w+$|^spec\.", base)))


def locked_names(spec_dir):
    """Return the files the spec folder's tests lock holds; empty when it has none or it cannot be read."""
    try:
        return set(check_tests_locked.locked_files(check_tests_locked.parse_lock(
            read(os.path.join(spec_dir, "tests-lock.json")) or "")))
    except check_tests_locked.InvalidLock:
        return set()


def names_evidence(cell, repo, rev="HEAD", index=None, locked=()):
    """Say whether a 'Tests that prove it' cell names a file the repo has, or the command that was run.

    With a tests lock (`locked` names its files), the file named must be a locked one or look like a test.
    """
    if COMMAND.search(cell.strip()):
        return True
    named = [name.lstrip("./") for name in FILE.findall(cell)]
    if repo is None:
        return bool(named)
    paths, bases, stems = index or tracked_index(repo, rev)
    for name in named:
        found = []
        if name in paths:
            found = [name]
        elif "/" not in name and name in bases:
            found = [path for path in paths if os.path.basename(path) == name]
        elif "/" not in name and name.rsplit(".", 1)[-1] in stems:
            found = [path for path in paths if os.path.splitext(os.path.basename(path))[0] == name.rsplit(".", 1)[-1]]
        if found and (not locked or any(path in locked or looks_like_test(path) for path in found)):
            return True
    return False


def project_rule_problems(verify):
    """Return what is wrong with the 'Project rules' table of an item's record: missing, empty, or a rule unproven."""
    lines = section(verify, "Project rules")
    if not any(line.strip().startswith("|") for line in lines):
        return ["verify.md: an item of a project needs a '## Project rules' table (rule, its test, the runner's line)."]
    body = [cells for cells in table_rows(lines) if any(cells)]
    if not body:
        return ["verify.md: the 'Project rules' table has no row; list each rule that applies, with its test and the "
                "runner's line; a project with no rule writes the one row | none | none | none |."]
    if len(body) == 1 and body[0][0].lower() == "none" and all(cell.lower() in ("", "none") for cell in body[0][1:]):
        return []
    found = []
    for cells in body:
        cells = cells + [""] * (3 - len(cells))
        rule, test, line = cells[0] or "(unnamed rule)", cells[1], cells[2]
        if not test or not line:
            found.append(f"verify.md: project rule '{rule}' needs its test and the runner's line.")
        elif ran_verdict(line):
            found.append(f"verify.md: project rule '{rule}': the runner's line is no proof; {ran_verdict(line)}.")
    return found


def problems(spec_dir, repo=None, rev="HEAD"):
    """Return what is wrong with the form of verify.md against spec.md; nothing when it is well formed."""
    spec, verify = read(os.path.join(spec_dir, "spec.md")), read(os.path.join(spec_dir, "verify.md"))
    if spec is None:
        return [f"{spec_dir} has no spec.md."]
    ids = [req_id for req_id, _ in requirement_rows(spec, "Requirements")]
    if not ids:
        return ["spec.md has no requirement rows (R1, R2, ...) under '## Requirements', so nothing can be verified."]
    if len(ids) > MAX_ROWS:
        raise TooManyRows(f"more than {MAX_ROWS} requirement rows")
    found = [f"spec.md lists {req_id} more than once." for req_id, n in sorted(collections.Counter(ids).items())
             if n > 1]
    if verify is None:
        return [*found, f"{spec_dir} has no verify.md. Run the verify stage first."]
    commit, spec_hash, lock = header(verify)
    if commit is None or not re.fullmatch(r"[0-9a-f]{40}", commit):
        found.append("verify.md: 'Commit verified:' must be followed by the full 40-character commit hash.")
    if spec_hash is None or not re.fullmatch(r"[0-9a-f]{64}", spec_hash):
        found.append("verify.md: 'Spec: sha256' must be followed by the 64-character hash of spec.md.")
    if lock is None or not (lock == "none" or re.fullmatch(r"[0-9a-f]{64}", lock)):
        found.append("verify.md: 'Tests lock: sha256' must be followed by the hash of tests-lock.json, or none.")
    table = rows(verify)
    if len(table) > MAX_ROWS:
        raise TooManyRows(f"more than {MAX_ROWS} requirement rows")
    seen = [cells[0] for cells in table]
    counts, have = collections.Counter(seen), set(seen)
    found += [f"verify.md: {req_id} has no row." for req_id in ids if req_id not in have]
    found += [f"verify.md: {quoted(req_id)} has more than one row." for req_id, n in sorted(counts.items()) if n > 1]
    found += [f"verify.md: {quoted(req_id)} is not a requirement in the spec." for req_id in sorted(have - set(ids))]
    index = tracked_index(repo, rev) if repo else None
    locked = locked_names(spec_dir)
    wording = dict(requirement_rows(spec, "Requirements"))
    found += [f"verify.md: {quoted(cells[0])} copies the spec's wording; leave that cell '-' and name it by ID only"
              for cells in table if cells[0] in wording and copies_wording(wording[cells[0]], cells[:2])]
    for cells in table:
        req_id, tests, result, reason = quoted(cells[0]), cells[2], cells[5].lower(), cells[6]
        if result not in RESULTS:
            found.append(f"verify.md: {req_id} result is '{quoted(cells[5])}'; "
                         "it must be exactly pass, fail or cannot tell.")
        elif result == "pass" and not names_evidence(tests, repo, rev, index, locked):
            found.append(
                f"verify.md: {req_id} is a pass but 'Tests that prove it' names no file"
                f"{' the production repo has at this commit' if repo else ''}; name the test file, or start the "
                "cell with 'command:' when the requirement was proven by running the program. "
                "With a tests lock, the file must be a locked one or a test file."
            )
        elif result == "pass" and ran_verdict(cells[3]):
            found.append(f"verify.md: {req_id} is a pass but 'Ran and passed' says '{quoted(cells[3])}'; "
                         f"{ran_verdict(cells[3])}.")
        elif result != "pass" and not reason:
            found.append(f"verify.md: {req_id} is '{result}' with no reason.")
    if os.path.exists(os.path.join(spec_dir, loop_paths.ITEM)):
        found += project_rule_problems(verify)
    return found
