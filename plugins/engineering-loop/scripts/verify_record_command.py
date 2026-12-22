"""Table cells verify.md may write: a decorated pass, a proof by a command, a Rust test inside its source file."""
import os
import re

import check_sizing
from loop_md import section, table_rows
from verify_record_base import COMMAND, FILE, RESULTS, read
from verify_record_git import git_out
from verify_record_ran import ran_verdict
from verify_record_runners import read_runners
from verify_record_summaries import COUNT_AFTER, COUNT_BEFORE, ZERO_TESTS

NOTE = re.compile(r" *\(see R[0-9]+(?:(?:, | and )R[0-9]+)*\)$", re.IGNORECASE)
EMPHASIS = re.compile(r"(\*\*|__|\*|_)(\S(?:.*\S)?)\1")
EXIT_PART = re.compile(r"exit(?: (?:code|status))? *[:=]? *([0-9]{1,3})(?![\w?])( *\(as required\))?",
                       re.IGNORECASE)
OUTPUT_PART = re.compile(r"(?:(?:output|printed|prints|stdout|stderr) *:? *)?((?:(`+)(.*?)\2 *)+)", re.IGNORECASE)
NO_OUTPUT = re.compile(r"no output *\(as required\)", re.IGNORECASE)
BETWEEN = re.compile(r" *(?:[,;] *)?(?:and )?")
CHUNK = re.compile(r"(`+)(.*?)\1")
NO_TEST = re.compile(r"`?(?:none|command)`? *(?::|$)", re.IGNORECASE)
RUST_NAME = re.compile(r"(?<![\w./-])([\w./-]+\.rs)`? *(?::{1,2}|,)? *`?((?:\w+::)+\w+)")
RUST_COMMENT = re.compile(r"/\*.*?\*/|^[ \t]*//[^\n]*$", re.DOTALL | re.MULTILINE)


REQUIRED = re.compile(r" *\(as required\)", re.IGNORECASE)
NOTHING_BUT_DOTS = re.compile(r"[.\u2026\s]+")
ERROR_REPORTS = tuple(re.compile(pattern) for pattern in (
    r"traceback \(most recent call last\)|command not found|no such file|permission denied|segmentation fault"
    r"|\bsegfault\b|core dumped|\bnot run\b|\bdid not\b|\bbuild failed\b|\bpanicked at\b",
    # a failure word where a program reports: first in the output or a line of it, after its name at most
    r"(?:^|<br */?>|\\n)\s*(?:[\w./-]+: )*(?:fail|failed|failure|errors?|fatal|panic|exception|killed|aborted|crashed"
    r"|timeout|timed out|uncaught)(?![\w-])(?! *[:=] *0\b)",
    r"(?<![-\w\"])(?:error|fatal|panic)(?: *:|!)(?! *0\b)",
    r"\b(?:fail|failed)[.!]?$",
    r"\"(?:error|errors|exception|failure)\" *: *(?:\"[^\"]|\{ *\"|\[ *[^\] ])",
    r"\"(?:status|result|state)\" *: *\"(?:fail|failed|error)\"",
))


def result_word(cell):
    """Return the result a cell states, or None.

    Only a pass may be written with emphasis or a '(see R1)' note: other readers take the plain words.
    """
    plain = cell.strip().lower()
    if plain in RESULTS:
        return plain
    bare = NOTE.sub("", cell.strip())
    inner = EMPHASIS.fullmatch(bare)
    bare = NOTE.sub("", inner.group(2)) if inner else bare
    return "pass" if bare.lower() == "pass" else None


def output_is_a_failure(output):
    """Say whether the output of a command that exited 0 is itself a report of an error, a failed or empty test run,
    or nothing but dots."""
    text = " ".join(output.lower().split())
    counted = [found.group(1) for found in COUNT_BEFORE.finditer(text)] + COUNT_AFTER.findall(text)
    return bool(NOTHING_BUT_DOTS.fullmatch(text) or any(pattern.search(text) for pattern in ERROR_REPORTS)
                or any(count not in ("0", "no") for count in counted) or ZERO_TESTS.search(text)
                or read_runners(text)[2])


def command_proof(tests, ran):
    """Return why a 'command:' row is no proof, or None.

    The tests cell names the command; the ran cell is its exit status and its exact output between backticks, and
    nothing else. A nonzero status, or no output, needs '(as required)'.
    """
    named = tests.strip().strip("`").strip()
    if not COMMAND.search(tests.strip()) or not named[len("command:"):].strip(" `"):
        return "it names no command"
    text, at, exits, outputs, silent = ran.strip(), 0, [], [], False
    while at < len(text):
        found = EXIT_PART.match(text, at)
        if found:
            exits.append(found)
        else:
            found = NO_OUTPUT.match(text, at)
            silent = silent or found is not None
            if not found:
                found = OUTPUT_PART.match(text, at)
                if not found:
                    return "write only the exit status and the exact output between backticks"
                marked = REQUIRED.match(text, found.end())
                outputs += [(chunk.group(2), marked is not None) for chunk in CHUNK.finditer(found.group(1))]
                found = marked or found
        at = BETWEEN.match(text, found.end()).end()
    if len(exits) != 1:
        return "it needs exactly one exit status"
    status, required = int(exits[0].group(1)), exits[0].group(2)
    if status and not required:
        return "its exit status is not 0; write (as required) after it when the requirement asks for that"
    if not silent and not any(output.strip() for output, _ in outputs):
        return "it quotes no output; write 'no output (as required)' when the requirement asks for silence"
    if not status and any(not marked and output_is_a_failure(output) for output, marked in outputs):
        return ("its output reports an error or a failure; write (as required) after it when the requirement asks "
                "for that")
    return None


def planned_test(spec_dir, req_id):
    """Say whether the plan has a test for a requirement: its coverage row does not say 'none' or 'command'.

    No plan, or no row for the requirement, counts as a test: a command then proves nothing.
    """
    plan = read(os.path.join(spec_dir, "plan.md")) or ""
    mine = [cells for cells in table_rows(section(plan, "Requirement coverage")) if cells[0] == req_id]
    if not mine:
        return True
    return any(len(cells) < 3 or not NO_TEST.match(cells[2].strip())
               or any(check_sizing.is_test(name) for name in FILE.findall(" ".join(cells[1:]))) for cells in mine)


def unproven(spec_dir, req_id, tests, ran):
    """Return why a pass's 'Ran and passed' cell is no proof, or None.

    A row that names a command, for a requirement the plan gives no test, is read by its exit status and output
    instead of a test count.
    """
    why = ran_verdict(ran)
    if why is None or not COMMAND.search(tests.strip()):
        return why
    refused = command_proof(tests, ran)
    if refused:
        return f"{why}; as a command's proof: {refused}"
    if planned_test(spec_dir, req_id):
        return f"{why}; the plan has a test for this requirement, so a command does not prove it"
    return None


def rust_inline(cell, repo, rev, paths):
    """Say whether a cell names a test written in a Rust source file: 'src/lib.rs: tests::parses_empty'."""
    for path, name in RUST_NAME.findall(cell):
        source = git_out(repo, "show", f"{rev}:{path}") if path in paths else None
        if source is None:
            continue
        code = RUST_COMMENT.sub(" ", source.decode("utf-8", "replace"))
        *modules, test = name.split("::")
        if not all(re.search(rf"\bmod +{module}\b", code) for module in modules):
            continue
        found = re.search(r"((?:#\[[^\n]*\]\s*)+)(?:pub(?:\([^)]*\))? +)?(?:async +)?fn +" + test + r"\b", code)
        if found and re.search(r"#\[(?:\w+::)?(?:test|rstest)\b", found.group(1)) and "ignore" not in found.group(1):
            return True
    return False
