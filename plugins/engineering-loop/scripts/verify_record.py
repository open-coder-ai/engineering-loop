"""Read verify.md by one schema and one policy: is it well formed, is it about the current candidate, may it merge."""
import argparse
import collections
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata

import check_tests_locked
import loop_paths
from loop_md import console_replace, requirement_rows, section, table_rows

RESULTS = ("pass", "fail", "cannot tell")
BAD = r"(?:failed|fail|failures?|failing|errors?|errored)"
COUNT_BEFORE = re.compile(rf"\b(\d+|no)\s+(?:tests?\s+)?{BAD}\b")
COUNT_AFTER = re.compile(rf"(?:\b{BAD}\s*[:=]\s*|(?:^|#|ℹ)\s*fail\s+)(\d+)\b")
WRONG = re.compile(rf"\b{BAD}\b|\bfail\b|\bbuild failed\b")
NEGATED = re.compile(
    r"\bnot\s+(?:passed|pass|ok|run)\b|\bdid not\b|\bno tests?\b(?!\s+(?:failed|failures?|errors?))|\bnothing\b"
    r"|\bnone\b|\b0\s+(?:tests?\s+)?pass(?:ed|ing)?\b|\bpass(?:ed|ing)?\s*[:=]\s*0\b|\bno\s+passes\b"
)
PASSED_COUNT = (re.compile(r"\b(\d+)\s+(?:tests?\s+|specs?\s+|examples?\s+)?(?:passed|passing|pass)\b"),
                re.compile(r"\bpassed\s*[:=]\s*(\d+)\b"), re.compile(r"(?:^|#|ℹ)\s*pass\s+(\d+)\b"))
SKIPPED_COUNT = (re.compile(r"\b(\d+)\s+(?:tests?\s+)?(?:skipped|pending|ignored|xfailed|xfail|todo)\b"),
                 re.compile(r"\b(?:skipped|skips|pending|ignored)\s*[:=]\s*(\d+)\b"),
                 re.compile(r"\bexpected failures\s*=\s*(\d+)\b"))
RUN_COUNT = (re.compile(r"\btests?\s+run\s*[:=]\s*(\d+)\b"), re.compile(r"\b(\d+)\s+(?:examples?|total)\b"))
RAN_COUNT = re.compile(r"\bran\s+(\d+)\s+tests?\b")
UNITTEST = re.compile(r"\bran\s+([0-9]+)\s+tests?(?:\s+in\s+[0-9.]+\s*s)?[\s,.;:-]*\b(ok|failed)\b(?:\s*\(([^()]*)\))?")
UNITTEST_KINDS = ("failures", "errors", "skipped", "expected failures", "unexpected successes")
NOT_PASSED = {  # a count outside every recognised summary, by the unittest outcome it is
    "skipped": (re.compile(r"\b([0-9]+)\s+(?:tests?\s+)?(?:skipped|pending|ignored|todo)\b"),
                re.compile(r"\b(?:skipped|skips|pending|ignored)\s*[:=]\s*([0-9]+)\b")),
    "expected failures": (re.compile(r"\b([0-9]+)\s+(?:tests?\s+)?(?:xfailed|xfail|expected failures?)\b"),
                          re.compile(r"\b(?:expected failures|xfailed|xfail)\s*[:=]\s*([0-9]+)\b")),
    "unexpected successes": (re.compile(r"\b([0-9]+)\s+unexpected successes\b"),
                             re.compile(r"\bunexpected successes\s*[:=]\s*([0-9]+)\b")),
}
OUTCOME = r"[0-9]+\s+(?:tests?\s+)?[a-z]+(?:\s+[a-z]+)?"
PASS_UNIT = re.compile(rf"{OUTCOME}\s*,\s*")  # one outcome and its comma: a link of the chain before a pass count
PASS_CORE = re.compile(r"[0-9]+\s+(?:tests?\s+)?(?:passed|passing|pass)\b")
PASS_NEXT = re.compile(rf"\s*,\s*{OUTCOME}")  # a comma and one outcome after a pass count
SUITES = re.compile(r"\btest (?:suites?|files?)\b\s*:?.*?(?=\btests?\s*:|\btests?\s+\d|$)")
CASE_START = re.compile(r"(?<!\S)(?=(\S+)(\s+)passed\b)")  # at a word start only, so linear
GO_OK = re.compile(r"\bok\s+\S+\s+(?:\d[\d.]*s\b|\(cached\))")
CARGO = re.compile(r"\btest result:\s*(\w+)\.\s*(\d+) passed;\s*(\d+) failed;?(?:\s*\d+ ignored;?)?"
                   r"(?:\s*\d+ measured;?)?(?:\s*\d+ filtered out;?)?(?:\s*finished in [\d.]+s)?")
MAVEN = re.compile(r"\btests run:\s*(\d+),\s*failures:\s*(\d+),\s*errors:\s*(\d+)(?:,\s*skipped:\s*(\d+))?")
FAILURE_WORDS = (r"(?:time(?:d)?[\s-]?out|crash(?:ed)?|panic(?:ked)?|killed|aborted|segmentation fault|segfault"
                 r"|core dumped|interrupted|cancel(?:l)?ed)")
FAILURE_WORD = re.compile(rf"\b{FAILURE_WORDS}\b")
ZERO_FAILURE = re.compile(rf"\b0\s+{FAILURE_WORDS}\b|\b{FAILURE_WORDS}\s*[:=]\s*0\b"
                          r"|(?:^|#|\u2139)\s*cancel(?:l)?ed\s+0(?![\d.])")  # the last: node's '# cancelled 0'
BUN_RAN = re.compile(r"\bran\s+\d+\s+tests?\s+across\s+\d+\s+files?\b")
BUN_ZERO_FAIL = re.compile(r"(?<![\d.])0\s+fail\b")
GRADLE_BUILD = re.compile(r"\bbuild successful\b")  # a test task that ran: '> Task :app:test', not '...:testClasses'
GRADLE_TEST = re.compile(r">\s*task\s+(?::[\w.-]+)*:test(?![\w-])"  # the last segment is exactly 'test'
                         r"(?!\s+(?:up-to-date|no-source|skipped|from-cache|failed))")
ZERO_TESTS = re.compile(r"(?<![\d.])0\s+tests?\b|\btests?(?:\s+run)?\s*[:=]\s*0\b")  # a stated count of none
UNEXPECTED = re.compile(r"\bunexpected successes\s*=\s*\d+\b")
EXIT = re.compile(r"\b(?:exit(?:ed)?(?:\s+with)?(?:[\s_]+(?:status|code))?|return(?:ed)?(?:[\s_]+(?:status|code))?"
                  r"|returncode|rc|status)\s*[:=]?\s*(-?\d+)\b")
FAILURE_TOKEN = re.compile(rf"\b(?:{BAD}|{FAILURE_WORDS})\b")
OK_WORD = re.compile(r"(?<!not )\bok\b")
QUOTE_LIMIT = 60
FILE = re.compile(r"[\w./-]*\w\.\w+")
COMMAND = re.compile(r"^`?command:\s*\S")
COMMIT = re.compile(r"Commit verified:\s*\[?([^\s·\]]+)")
SPEC = re.compile(r"Spec:\s*sha256\s*\[?([^\s·\]]+)")
LOCK = re.compile(r"Tests lock:\s*sha256\s*\[?([^\s·\]]+)")
TEXT_FORM = "Hashed: text, LF line endings"
SEALED = re.compile(r"·\s*Results:\s*sha256\s+([0-9a-f]{64})\s+rows((?:\s+[0-9a-f]{10})*)\s*(?:·|$)")
SEAL_FIELD = re.compile(r"\s*·\s*Results:.*$")
STAMP_LINE = re.compile(r"^- (?:Commit verified: \S+|Snapshot verified: \S+ · Manifest: sha256 \S+) · Spec: sha256 .*$",
                        re.MULTILINE)
STAMP_ORDER = ("verified:", "Spec:", "Tests lock:", "Results:")
RESEAL = "Re-verify with a fresh verifier agent, then run verify_record.py seal [spec-folder]."
TEXT_MARK = re.compile(r"·\s*Hashed:\s*text, LF line endings\s*(?:·|$)")
BRANCH_NAME = loop_paths.FEATURE_BRANCH
FULL_COMMIT = re.compile(r"[0-9a-fA-F]{40}")
TEST_FOLDERS = ("test", "tests", "spec", "specs", "__tests__")
SUMMARY_LIMIT = 140
HISTORY_NOTE = "lock history: not available in this checkout"
MOVED_NOTE = "locked test changed, see record"
BRANCH_NOTE = "default branch comparison: "
DEFAULT_REFS = ("refs/remotes/origin/main", "refs/remotes/origin/master", "refs/heads/main", "refs/heads/master")
TAIL = "Verified by a fresh agent that took no part in the build"
MAX_BYTES = 2 * 1024 * 1024
NET_TIMEOUT = 120
MAX_ROWS = 500
READ_AS_WRITTEN = "the verifier's table, read as written; this check runs no tests"


class CannotCheck(Exception):
    """The record could not be compared with the repository, so there is no verdict."""


class CannotJudge(Exception):
    """The CI inputs could not be read, so there is no verdict; the text is fit for a status line."""


class TooManyRows(CannotJudge, CannotCheck):
    """A record or spec has more requirement rows than one judgement reads."""


def read(path):
    """Return a file's text, or None when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def refuse_unsafe(path):
    """Raise CannotJudge when a file is a symbolic link, not a regular file, or over 2 MB; an absent file passes."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as error:
        raise CannotJudge(f"{os.path.basename(path)} cannot be read: {error.strerror}") from error
    name = os.path.basename(path)
    if stat.S_ISLNK(info.st_mode):
        raise CannotJudge(f"{name} is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise CannotJudge(f"{name} is not a regular file")
    if info.st_size > MAX_BYTES:
        raise CannotJudge(f"{name} is over 2 MB")


def claim_of(folder):
    """Return a project folder's production key after the file checks; CannotJudge when it cannot be read."""
    refuse_unsafe(os.path.join(folder, loop_paths.CLAIM))
    try:
        return loop_paths.folder_claim(folder)
    except (loop_paths.NotSet, ValueError) as error:
        raise CannotJudge("a project folder's production key could not be read") from error


def sha256(path):
    """Return the sha256 of a file's bytes, or None when it is absent."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def text_sha256(path):
    """Return the sha256 of a text file in its canonical form (CRLF read as LF), or None when it is absent.

    So a checkout that writes CRLF line endings (core.autocrlf) stamps and checks the same text as one that writes LF.
    """
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


def same_text(stamped, path, hashed_text):
    """Say whether a stamped hash names the file: its canonical hash when the record is marked so, else its bytes."""
    return stamped is not None and stamped == (text_sha256(path) if hashed_text else sha256(path))


def head(repo, rev="HEAD"):
    """Return the production repo's current commit, or the commit a revision names."""
    result = loop_paths.run_in(repo, ["rev-parse", "--verify", f"{rev}^{{commit}}"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", check=False, timeout=NET_TIMEOUT)
    if result.returncode != 0:
        raise CannotCheck(f"git rev-parse {rev} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def in_repo(repo):
    """Say whether the folder is inside a git repository that has a commit."""
    return loop_paths.run_in(repo, ["rev-parse", "HEAD"], capture_output=True, check=False,
                             timeout=NET_TIMEOUT).returncode == 0


def lock_hash(spec_dir):
    """Return the canonical sha256 of the spec folder's tests-lock.json, or 'none' when it has none."""
    return text_sha256(os.path.join(spec_dir, "tests-lock.json")) or "none"


def text_form(text):
    """Say whether the record's own stamp line (the first 'Commit verified:' line) says it hashed the files' text."""
    found = COMMIT.search(text)
    if found is None:
        return False
    start = text.rfind("\n", 0, found.start()) + 1
    end = text.find("\n", found.end())
    return bool(TEXT_MARK.search(text[start:end if end >= 0 else len(text)]))


def header(text):
    """Return the commit, spec hash and tests-lock hash the record names; None for a field it lacks."""
    return tuple(found.group(1).lower() if found else None for found in (p.search(text) for p in (COMMIT, SPEC, LOCK)))


def rows(text):
    """Return every body row of the 'Every requirement' table, padded to its seven columns."""
    return [cells + [""] * (7 - len(cells)) for cells in table_rows(section(text, "Every requirement")) if cells[0]]


def row_digests(text):
    """Return one short digest per body row of the 'Every requirement' table, in order, over its normalised cells."""
    return [hashlib.sha256("\x1f".join(" ".join(cell.split()) for cell in cells).encode()).hexdigest()[:10]
            for cells in rows(text)]


def results_digest(digests):
    """Return the sha256 of the ordered row digests."""
    return hashlib.sha256("\n".join(digests).encode()).hexdigest()


def results_findings(text):
    """Return why the table is not the one the loop sealed: a missing seal, or each row added, gone or changed."""
    found_at = list(STAMP_LINE.finditer(text))
    lines = [found.group(0) for found in found_at]
    if len(lines) > 1:
        numbers = ", ".join(str(text.count("\n", 0, found.start()) + 1) for found in found_at)
        return [f"verify.md has {len(lines)} stamp lines (lines {numbers}); it must carry exactly the one the loop "
                f"printed. {RESEAL}"]
    sealed = SEALED.search(lines[0]) if lines else None
    where = [lines[0].find(word) for word in STAMP_ORDER] if lines else []
    if sealed is not None and (min(where) < 0 or where != sorted(where)):
        return [f"verify.md stamp line has its fields out of order or missing. {RESEAL}"]
    if sealed is None:
        return ["verify.md carries no results seal (an older stamp, or the record was never sealed), so the table "
                f"cannot be trusted as written. {RESEAL}"]
    stamped, now = sealed.group(2).split(), row_digests(text)
    if stamped == now and sealed.group(1) == results_digest(now):
        return []
    named = [row[0] for row in rows(text)]
    found = [f"verify.md row {n} ({quoted(named[n - 1])}) is not the row that was sealed; the verifier's table was "
             f"edited. {RESEAL}" for n in range(1, min(len(now), len(stamped)) + 1) if now[n - 1] != stamped[n - 1]]
    found += [f"verify.md row {n} ({quoted(name)}) was added after the table was sealed. {RESEAL}"
              for n, name in enumerate(named[len(stamped):], len(stamped) + 1)]
    found += [f"verify.md row {n} was deleted after the table was sealed. {RESEAL}"
              for n in range(len(now) + 1, len(stamped) + 1)]
    return found or [f"verify.md results do not match their seal. {RESEAL}"]


def seal(spec_dir):
    """Write the results seal onto the stamp line of verify.md; CannotJudge when it has no stamp line or no rows."""
    path = os.path.join(spec_dir, "verify.md")
    refuse_unsafe(path)
    text = read(path)
    line = STAMP_LINE.search(text or "")
    digests = row_digests(text or "")
    if line is None or not digests:
        raise CannotJudge("verify.md needs its stamp line and its 'Every requirement' rows before it can be sealed")
    stamp = SEAL_FIELD.sub("", line.group(0)).rstrip()
    sealed = f"{stamp} · Results: sha256 {results_digest(digests)} rows {' '.join(digests)}"
    loop_paths.write_atomic(path, text[:line.start()] + sealed + text[line.end():])
    return sealed


def tracked(repo, rev="HEAD"):
    """Return the paths the production repo has at HEAD, or at the given commit."""
    result = loop_paths.run_in(repo, ["ls-tree", "-r", "--name-only", "-z", rev], capture_output=True,
                               check=False, timeout=NET_TIMEOUT)
    names = result.stdout.decode("utf-8", "surrogateescape").split("\0")
    return [name for name in names if name] if result.returncode == 0 else []


def tracked_index(repo, rev="HEAD"):
    """Return (paths, base names, stems) of the files the production repo has at a commit; listed once."""
    paths = tracked(repo, rev)
    return set(paths), {os.path.basename(path) for path in paths}, {
        os.path.splitext(os.path.basename(path))[0] for path in paths}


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


def cargo_total(text):
    """Return (passed summed over every cargo 'test result' line, why not); any non-ok result refuses."""
    total = 0
    for status, passed, failed in CARGO.findall(text):
        if status != "ok" or int(failed):
            return 0, "it reports a failed cargo test result"
        total += int(passed)
    return total, None if total or not CARGO.search(text) else "no test passed (none ran, or all were ignored)"


def maven_total(text):
    """Return (passes over several Maven 'Tests run:' lines, why not); one line is left to the general reading."""
    found = [tuple(int(part or 0) for part in match) for match in MAVEN.findall(text)]
    if len(found) < 2:
        return 0, None
    if any(failures or errors for _, failures, errors, _ in found):
        return 0, "it reports a failure or error count"
    ran = [run - skipped for run, _, _, skipped in found]
    total = ran[-1] if found[-1][0] == sum(run for run, *_ in found[:-1]) else sum(ran)
    return total, None if total >= 1 else "no test passed (all were skipped, or none ran)"


def unittest_passes(text):
    """Return (text without its unittest summaries, (passes, kinds stated) for each, why not).

    'Ran N tests ... OK (skipped=s, expected failures=x, unexpected successes=u)' holds at most N - s - x - u ordinary
    passes; FAILED, or any failure or error, refuses.
    """
    parts, last, passes = [], 0, []
    for found in UNITTEST.finditer(text):
        counts = {}
        for item in filter(None, (part.strip() for part in (found.group(3) or "").split(","))):
            kind, _, value = (piece.strip() for piece in item.partition("="))
            if kind not in UNITTEST_KINDS or kind in counts or not re.fullmatch(r"[0-9]+", value):
                return text, [], "its unittest summary names an outcome that cannot be read"
            counts[kind] = int(value)
        if found.group(2) == "failed" or counts.get("failures") or counts.get("errors"):
            return text, [], "it reports a failure or error count"
        passes.append((int(found.group(1)) - sum(counts.get(kind, 0) for kind in UNITTEST_KINDS[2:]), set(counts)))
        parts.append(f"{text[last:found.start()]} ")
        last = found.end()
    return "".join(parts) + text[last:], passes, None


def pass_clause_cores(text, start, known):
    """Return the deepest pass-count position reachable from start along the comma chain, or None; memoised in known."""
    chain, found = [], None
    while start is not None and start not in known:
        chain.append(start)
        link = PASS_UNIT.match(text, start)
        start = link.end() if link else None
    if start is not None:
        found = known[start]
    for node in reversed(chain):
        if found is None and PASS_CORE.match(text, node):
            found = node
        known[node] = found
    return found


def strip_pass_clauses(text):
    """Replace each 'outcomes, N passed, outcomes' clause with a space; linear, equal to the old one-regex sub."""
    parts, last, known = [], 0, {}
    for run in re.finditer(r"[0-9]+", text):
        start = run.start()
        if start < last:
            continue
        core = pass_clause_cores(text, start, known)
        if core is None:
            continue
        end = PASS_CORE.match(text, core).end()
        while True:
            more = PASS_NEXT.match(text, end)
            if not more:
                break
            end = more.end()
        parts.append(text[last:start] + " ")
        last = end
    return "".join(parts) + text[last:]


def unittest_total(text, units):
    """Return (the unittest summaries' ordinary passes, why not), each summary read on its own.

    A skip, expected-failure or unexpected-success count outside every recognised summary (unittest's own parentheses,
    or a clause that holds a 'N passed' count, as pytest and jest write it) is subtracted, unless the parentheses
    already gave that kind; a summary, or all of them, left with no ordinary pass refuses.
    """
    if not units:
        return 0, None
    outside, stated = strip_pass_clauses(text), set().union(*(kinds for _, kinds in units))
    off = sum(int(found) for kind, patterns in NOT_PASSED.items() if kind not in stated
              for pattern in patterns for found in pattern.findall(outside))
    total = sum(passes for passes, _ in units) - off
    if total < 1 or any(passes < 1 for passes, _ in units):
        return 0, "no test passed (all were skipped, expected failures or unexpected successes)"
    return total, None


def numbers(patterns, text):
    """Return every integer the patterns capture from the text."""
    return [int(found) for pattern in patterns for found in pattern.findall(text)]


def case_passes(text):
    """Return (how many 'path::name passed' results the text holds, the text without them), in one linear scan."""
    count, parts, last = 0, [], 0
    for found in CASE_START.finditer(text):
        start, word = found.start(), found.group(1)
        if start >= last and "::" in word[1:-1]:
            parts.append(text[last:start] + " ")
            last, count = start + len(word) + len(found.group(2)) + len("passed"), count + 1
    return count, "".join(parts) + text[last:]


def ran_verdict(cell):
    """Return why a 'Ran and passed' cell is not evidence of a pass, or None when it is; a count is needed."""
    text = " ".join(cell.strip().lower().split())
    text = re.sub(r"^yes\b[\s,:;.-]*", "", text)
    gradle = 1 if GRADLE_BUILD.search(text) and GRADLE_TEST.search(text) and not ZERO_TESTS.search(text) else 0
    cargo, why = cargo_total(text) if "test result:" in text else (0, None)
    maven, why = maven_total(text) if not why and "tests run:" in text else (0, why)
    if why:
        return why
    if cargo:
        text = CARGO.sub(" ", text)
    text = MAVEN.sub(" ", text) if maven else text
    if "ran" in text and "test" in text:
        text, units, why = unittest_passes(text)
    else:
        units = []
    unit_passes, why = unittest_total(text, units) if not why else (0, why)
    if why:
        return why
    negated = ("not" in text or "nothing" in text or "none" in text or
               ("no" in text and ("test" in text or "passes" in text)) or
               ("0" in text and "pass" in text))
    if negated and NEGATED.search(text):
        return "it says nothing passed or that the run did not pass"
    exits = [int(code) for code in EXIT.findall(text)] if any(
        mark in text for mark in ("exit", "return", "rc", "status")) else []
    if any(code != 0 for code in exits):
        return "it names a nonzero exit status"
    cases, without = case_passes(text) if "passed" in text and "::" in text else (0, text)
    goes = len(GO_OK.findall(text)) if "ok" in text else 0
    go_replaced = "ok" in without and GO_OK.search(without) is not None
    text = GO_OK.sub(" ", without) if go_replaced else without
    filtered = not (cargo or maven or units or cases or go_replaced)
    if "/" in text or "\\" in text or "::" in text or "." in text or not filtered:
        text = " ".join(word for word in text.split()
                        if FAILURE_TOKEN.search(word) or not re.search(r"[/\\]|\w\.\w|::", word))
    failure_marks = ("time", "crash", "panic", "killed", "aborted", "segmentation fault", "segfault",
                     "core dumped", "interrupted", "cancel")
    if any(mark in text for mark in failure_marks) and FAILURE_WORD.search(ZERO_FAILURE.sub(" ", text)):
        return "it names a timeout, crash, abort or interruption"
    suites = SUITES.findall(text) if "test suite" in text or "test file" in text else []
    for suite in suites:
        if any(int(count.replace("no", "0")) for count in COUNT_BEFORE.findall(suite)) or any(
                int(count) for count in COUNT_AFTER.findall(suite)):
            return "it reports a failed or errored test suite"
    if suites:
        text = SUITES.sub(" ", text)
    if "unexpected successes" in text:
        text = UNEXPECTED.sub(" ", text)
    skipped = numbers(SKIPPED_COUNT, text) if any(
        mark in text for mark in ("skip", "pending", "ignored", "xfail", "todo", "expected failures")) else []
    if "expected failures" in text:
        text = re.sub(r"\bexpected failures\s*=\s*\d+", " ", text)
    if "fail" in text or "error" in text:
        bad = [int(found.group(1).replace("no", "0")) for found in COUNT_BEFORE.finditer(text)]
        bad += [int(found) for found in COUNT_AFTER.findall(text)]
        bad += [int(found) for found in re.findall(r"\b(?:failures|errors)\s*=\s*(\d+)", text)]
    else:
        bad = []
    if any(bad):
        return "it reports a failure or error count"
    if "fail" in text or "error" in text:
        rest = COUNT_AFTER.sub(" ", COUNT_BEFORE.sub(" ", text))
        rest = re.sub(r"\b(?:failures|errors)\s*=\s*\d+", " ", rest)
    else:
        rest = text
    if WRONG.search(rest):
        return "it names a failure without a count"
    has_digit = re.search(r"\d", text) is not None
    passed = numbers(PASSED_COUNT, text) if "pass" in text and has_digit else []
    ran = numbers(RUN_COUNT, text) if has_digit and any(
        mark in text for mark in ("test", "example", "total")) else []
    unit = numbers((RAN_COUNT,), text) if has_digit and "ran" in text else []
    bun = BUN_RAN.search(text) and passed and BUN_ZERO_FAIL.search(text)
    if unit and not (OK_WORD.search(text) or bun):
        return "it gives a run count without the runner's OK"
    ran += unit
    for values in (passed, skipped, ran):
        if len(set(values)) > 1:
            return "its summaries disagree"
    cases += unit_passes
    total = (passed[0] if passed else 0) + cases + (1 if goes and not passed else 0) + cargo + maven + gradle
    if ran and not passed and not cases:
        total = ran[0] - (skipped[0] if skipped else 0)
    elif ran and passed and ran[0] != passed[0] + (skipped[0] if skipped else 0):
        return "its summaries disagree"
    if total >= 1:
        return None
    if ran or skipped or passed:
        return "no test passed (all were skipped, or none ran)"
    return "no test count found; say what ran: the runner's summary line"


def stale(spec_dir, repo, rev="HEAD"):
    """Return why the record is not about the current candidate; nothing when it is. Needs a well-formed header."""
    verify = read(os.path.join(spec_dir, "verify.md")) or ""
    commit, spec_hash, lock = header(verify)
    hashed_text = text_form(verify)
    found, now = [], head(repo, rev)
    if commit != now:
        found.append(
            f"verify.md verified commit {str(commit)[:12]}, but the branch is now at {now[:12]}. "
            "Verify again with a fresh verifier agent; evidence does not carry over to a later commit."
        )
    if not same_text(spec_hash, os.path.join(spec_dir, "spec.md"), hashed_text):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    path = os.path.join(spec_dir, "tests-lock.json")
    if not (lock == "none" and not os.path.exists(path) or lock != "none" and same_text(lock, path, hashed_text)):
        found.append(
            "tests-lock.json is not the one that was verified. Verify again against the tests as they are now."
        )
    return found + results_findings(verify)


def not_all_pass(spec_dir, cannot_tell=False):
    """Return why the record may not go on: a fail never may, and to merge every requirement must be a pass."""
    found = []
    for cells in rows(read(os.path.join(spec_dir, "verify.md")) or ""):
        result = cells[5].lower()
        if result == "fail":
            found.append(f"{quoted(cells[0])} is 'fail' in verify.md. Fix it through the plan stage and verify again.")
        elif result == "cannot tell" and not cannot_tell:
            found.append(
                f"{quoted(cells[0])} is 'cannot tell' in verify.md. The loop may not merge this itself: "
                "leave the pull request open for a person."
            )
    return found


def repeat_setting(spec_dir):
    """Return (k, finding) from a 'Repeat new tests:' line in the spec folder's or its project's preflight.md."""
    import check_backlog
    for folder in (spec_dir, os.path.dirname(os.path.abspath(spec_dir))):
        path = os.path.join(folder, "preflight.md")
        refuse_unsafe(path)
        text = read(path)
        if text is not None and check_backlog.preflight_value(text, "Repeat new tests") is not None:
            return check_backlog.repeat_count(text)
    return None, None


def repeat_state(spec_dir, repo):
    """Return ([why the runs may not stamp], True when k is set and no run names a test).

    Each .run/repeat-N.txt starts with 'commit [sha]' (the commit verified) and holds 'pass|fail|skip [test id]' lines;
    blank lines are ignored and an empty file means the task added no test. Only a test that both passed and failed
    is flaky; one skipped in some runs and passing in others is not.
    """
    k, problem = repeat_setting(spec_dir)
    if problem or k is None:
        return ([problem] if problem else []), False
    now, seen, runs = head(repo), collections.defaultdict(set), []
    for number in range(1, k + 1):
        name = f"repeat-{number}.txt"
        path = os.path.join(spec_dir, ".run", name)
        refuse_unsafe(path)
        text = read(path)
        if text is None:
            return [f"Repeat new tests is {k}: .run/{name} is missing; run the tests the task added {k} times"], False
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        runs.append(set())
        if lines and lines[0] != f"commit {now}":
            return [f".run/{name} is not about commit {now[:12]}: its first line must be 'commit [sha]'; "
                    "run the tests again and rewrite every repeat file"], False
        for line in lines[1:]:
            result, _, test = line.partition(" ")
            if result not in ("pass", "fail", "skip") or not test.strip():
                return [f".run/{name}: '{quoted(line)}' is not 'pass|fail|skip [test id]'"], False
            seen[test.strip()].add(result)
            runs[-1].add(test.strip())
    if not seen:
        return [], True
    for number, run in enumerate(runs, 1):
        if run != set(seen):
            return [f".run/repeat-{number}.txt does not name the same tests as the other runs"], False
    flaky = sorted(test for test, results in seen.items() if {"pass", "fail"} <= results)
    return ([f"flaky: {', '.join(flaky)}; not stamped"] if flaky else []), False


def repeat_findings(spec_dir, repo):
    """Return why the k runs of the new tests may not stamp; see repeat_state."""
    return repeat_state(spec_dir, repo)[0]


def findings(spec_dir, repo, merge=False, pull_request=False):
    """Return every reason the record does not stand: form, staleness, then the pull request or merge policy."""
    head(repo)
    found = problems(spec_dir, repo)
    if found:
        return found
    found = stale(spec_dir, repo) + repeat_findings(spec_dir, repo)
    if merge or pull_request:
        found += not_all_pass(spec_dir, cannot_tell=not merge)
    return found


def stamp_line(spec_dir, repo):
    """Return the header line a record for the current candidate must carry."""
    spec_hash = text_sha256(os.path.join(spec_dir, "spec.md"))
    if spec_hash is None:
        raise CannotCheck(f"{spec_dir} has no spec.md")
    return (f"- Commit verified: {head(repo)} · Spec: sha256 {spec_hash} · "
            f"Tests lock: sha256 {lock_hash(spec_dir)} · {TEXT_FORM} · {TAIL}")


def quoted(cell):
    """Return an agent-written cell as one line of at most QUOTE_LIMIT characters, cut with '...', for a finding."""
    quote = " ".join(cell.split())
    return quote if len(quote) <= QUOTE_LIMIT else quote[:QUOTE_LIMIT] + "..."


def clean(text, hidden=()):
    """Return text as one plain line: runner paths replaced by their names, control characters and backticks gone."""
    for name, path in sorted(hidden, key=lambda item: -len(item[1])):
        text = text.replace(path, name) if len(path) > 1 else text
    text = "".join(" " if unicodedata.category(char)[0] == "C" else "'" if char == "`" else char for char in text)
    return " ".join(text.split())


def summary(outcome, detail=""):
    """Return the one-line verdict for a commit status: at most 140 characters, no path."""
    line = f"engineering-loop: {outcome}" + (f" {detail}" if detail else "")
    return line if len(line) <= SUMMARY_LIMIT else line[: SUMMARY_LIMIT - 3].rstrip() + "..."


def ci_spec_folder(args, specs):
    """Return the spec folder the CI arguments name: given directly, or found from the branch and production key."""
    if args.spec_folder:
        parts = args.spec_folder.replace("\\", "/").split("/")
        found = os.path.join(specs, *parts)
        inside = not os.path.isabs(args.spec_folder) and ".." not in parts
        links = any(os.path.islink(os.path.join(specs, *parts[:count])) for count in range(1, len(parts) + 1))
        if inside and not links and os.path.isdir(found) and os.path.realpath(found).startswith(
                os.path.realpath(specs) + os.sep):
            return found
        raise CannotJudge("spec folder not found")
    named = BRANCH_NAME.fullmatch(args.branch)
    if named is None:
        under = ": it is under loop/ but not a valid name, so nothing is judged"
        why = under if args.branch[:5] == "loop/" else ""
        raise CannotJudge("the branch is not loop/[feature] or loop/NNN-slug" + why)
    key = args.production_key.strip().lower()
    projects = []
    for name in sorted(os.listdir(specs)):
        folder = os.path.join(specs, name)
        if name.startswith(".") or os.path.islink(folder) or not os.path.isdir(folder):
            continue
        claim = claim_of(folder)
        if claim and claim.lower() == key:
            projects.append(folder)
    if len(projects) != 1:
        raise CannotJudge(f"{len(projects)} project folders hold the production key, not one")
    found = os.path.join(projects[0], named.group(1))
    if not os.path.isdir(found):  # not a layout-1 spec folder: a layout-2 feature folder inside a split
        try:
            found = loop_paths.feature_dir({"folder": projects[0]}, named.group(1)) or found
        except loop_paths.NotSet as error:
            raise CannotJudge(str(error)) from error
    if not os.path.isdir(found) or os.path.islink(found):
        raise CannotJudge("no spec folder is named by the branch")
    return found


def ci_findings(folder, production, commit, merge, history=None):
    """Return the findings, prefixed as the local checks do, and three notes: no lock history, changed, unreadable."""
    import loop_gate

    for name in ("spec.md", "verify.md", "tests-lock.json"):
        refuse_unsafe(os.path.join(folder, name))
    found = [f"verified: {item}" for item in problems(folder, production, commit)]
    if not found:
        found = [f"verified: {item}" for item in stale(folder, production, commit)]
        found += [f"verified: {item}" for item in not_all_pass(folder, cannot_tell=not merge)]
    try:
        if history is None:
            history = check_tests_locked.history_of(folder)
        with contextlib.redirect_stderr(io.StringIO()):
            _, changed = check_tests_locked.lock_problems(production, folder, commit)
        found += [
            f"tests locked: {name} {why} at commit {commit[:12]}. Restore it; a locked test "
            "changes only through check_tests_locked.py lock with --reason and --approved-by."
            for name, why in sorted(changed.items())
        ]
        locks = check_tests_locked.committed_locks(folder, history) if history else []
        lost = loop_gate.rule_lock_kept(folder, history, unreadable=False)
        found += lost
        moved = bool(lost or check_tests_locked.changed_in_history(folder, locks))
        cannot = history is not None and history.unreadable_in(os.path.basename(os.path.abspath(folder)))
    except check_tests_locked.HistoryUnreadable as error:
        raise CannotJudge(str(error)) from error
    except (SystemExit, loop_gate.CannotCheck) as error:
        raise CannotJudge("tests-lock.json is not a valid tests lock") from error
    if moved and merge:
        found.append("tests locked: a locked test changed after it was locked; a person must look")
    if cannot and merge:
        found.append(f"tests locked: {check_tests_locked.LOCK_UNREADABLE}; a person must look")
    found += loop_gate.rule_no_loop_files(tracked(production, commit))
    try:
        project = os.path.dirname(os.path.abspath(folder))
        paths = {"folder": project, "settings": os.path.join(project, loop_paths.SETTINGS)}
        item = loop_gate.item_of(folder, paths, history)[0]
        found += loop_gate.rule_no_secret_files(production, loop_gate.base_commit(production, paths, commit, item),
                                                commit)
    except loop_gate.CannotCheck as error:
        raise CannotJudge(f"the secret-name check cannot run (fetch the default branch): {error}") from error
    kept = os.path.exists(check_tests_locked.lock_path(folder))
    return found, kept and (history is None or history.shallow or not locks), moved and not merge, cannot and not merge


def git_out(repo, *args):
    """Return the stdout bytes of a read-only git command in repo, or None when it fails."""
    result = loop_paths.run_in(repo, list(args), capture_output=True, check=False, timeout=NET_TIMEOUT)
    return result.stdout if result.returncode == 0 else None


def default_ref(specs):
    """Return the full name of the default branch ref already in the specs checkout (no fetch), or None."""
    named = git_out(specs, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    current = git_out(specs, "symbolic-ref", "-q", "HEAD")
    named = named.decode("utf-8", "replace").strip() if named else ""
    if current and named == "refs/remotes/origin/" + current.decode("utf-8", "replace").strip()[len("refs/heads/"):]:
        named = ""  # a clone of one branch points origin/HEAD at that branch, so it does not name the default
    for ref in ([named] if named else []) + list(DEFAULT_REFS):
        if git_out(specs, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}") is not None:
            return ref
    return None


def default_differs(folder, ref, prefix):
    """Return (findings, notes): the lock or record stamp that differs from the default branch's, and a note for each
    file the default branch lacks (not compared)."""
    found, notes = [], []
    for name, label in (("tests-lock.json", "tests locked: "), ("verify.md", "verified: ")):
        there = git_out(folder, "show", f"{ref}:{prefix}{name}")
        if there is None:
            notes.append(f"{BRANCH_NOTE}{name} not compared (the default branch has no {name} for this spec)")
            continue
        here = (read(os.path.join(folder, name)) or "").replace("\r\n", "\n")
        there = there.decode("utf-8", "replace").replace("\r\n", "\n")
        if name == "verify.md":
            here, there = (found_.group(0) if found_ else None for found_ in
                           (STAMP_LINE.search(here), STAMP_LINE.search(there)))
        if here is None or here != there:
            what = "stamp line" if name == "verify.md" else "content"
            found.append(f"{label}{name} {what} differs from the specs default branch ({ref.split('/', 2)[-1]}); "
                         "a person must look")
    return found, notes


def missing_here(folder, ref, prefix):
    """Return the sibling spec folders the default branch has under the spec's parent that this checkout lacks."""
    parent = prefix.rstrip("/").rpartition("/")[0]
    tree = f"{ref}:{parent}" if parent else f"{ref}^{{tree}}"
    there = git_out(folder, "ls-tree", "--full-tree", "-d", "--name-only", tree)
    here = os.path.dirname(os.path.abspath(folder))
    return sorted(name for name in (there or b"").decode("utf-8", "replace").split("\n")
                  if name and not name.startswith(".") and not os.path.isdir(os.path.join(here, name)))


def default_branch(folder):
    """Compare the lock and the record stamp with the specs default branch; return (findings, notes).

    No network: only refs the checkout already holds. A new spec is 'not compared'; no ref is 'unmeasured'.
    """
    top = git_out(folder, "rev-parse", "--show-toplevel")
    prefix = git_out(folder, "rev-parse", "--show-prefix")
    ref = default_ref(folder) if top is not None and prefix is not None else None
    if ref is None:
        shallow = (git_out(folder, "rev-parse", "--is-shallow-repository") or b"").strip() == b"true"
        why = "shallow checkout without the default branch" if shallow else "no default branch in this checkout"
        return [], [f"{BRANCH_NOTE}unmeasured ({why}; fetch it)"]
    if git_out(folder, "rev-parse", f"{ref}^{{commit}}") == git_out(folder, "rev-parse", "HEAD"):
        return [], [f"{BRANCH_NOTE}not compared (the checkout is the default branch; "
                    "set SPECS_REF to compare a specs PR)"]
    prefix = prefix.decode("utf-8", "replace").strip()
    if git_out(folder, "cat-file", "-e", f"{ref}:{prefix.rstrip('/')}") is None:
        gone = missing_here(folder, ref, prefix)
        name = prefix.rstrip("/").rpartition("/")[2]
        names = ", ".join(gone[:5]) + (", ..." if len(gone) > 5 else "")
        moved = f", and {names} exist there but not here" if gone else ""
        tail = "; a move cannot be told from a new spec" if gone else ""
        return [], [f"{BRANCH_NOTE}not compared ({name} has no entry on the default branch{moved}{tail})"]
    return default_differs(folder, ref, prefix)


def ci(args):
    """Judge a record from two plain checkouts against a commit; print the findings, then one summary line."""
    specs, production = os.path.abspath(args.specs), os.path.abspath(args.production)
    hidden = [(name, path) for name, base in (("specs", specs), ("production", production))
              for path in {base, os.path.realpath(base)}]
    try:
        if bool(args.spec_folder) == bool(args.branch) or (args.branch and not args.production_key):
            raise CannotJudge("give --spec-folder, or --branch with --production-key")
        if not FULL_COMMIT.fullmatch(args.head):
            raise CannotJudge("--head is not a full 40-character commit")
        if not os.path.isdir(specs) or not os.path.isdir(production):
            raise CannotJudge("a checkout was not found")
        commit = args.head.lower()
        try:
            known = head(production, commit)
        except CannotCheck as error:
            raise CannotJudge("the commit is not in the production repo") from error
        if known != commit:
            raise CannotJudge("the commit is not in the production repo")
        folder = ci_spec_folder(args, specs)
        found, no_history, moved, cannot = ci_findings(folder, production, commit, args.merge)
        extra, branch_notes = default_branch(folder) if args.merge else ([], [])
        found += extra
    except CannotJudge as error:
        print(summary("could not judge:", str(error)))
        return 2
    except subprocess.TimeoutExpired:
        print(summary("could not judge:", "git timed out"))
        return 2
    lines = [clean(item, hidden) for item in found]
    for line in lines:
        print(line)
    note = f"; {HISTORY_NOTE}" if no_history else ""
    if no_history:
        print(f"engineering-loop: note: {HISTORY_NOTE}")
    for branch_note in branch_notes:
        print(f"engineering-loop: note: {branch_note}")
    if lines:
        print(summary("not verified:", f"{len(lines)} finding(s){note}; first: {lines[0]}"))
        return 1
    notes = [text for text, said in ((HISTORY_NOTE, no_history), (MOVED_NOTE, moved),
                                     (check_tests_locked.LOCK_UNREADABLE, cannot)) if said]
    notes += [note.partition(" (")[0] for note in branch_notes]
    print(summary("verified", f"({'; '.join(notes)})" if notes else ""))
    return 0


def main(argv=None):
    """Run check, stamp or ci; exit 0 when the record stands, 1 when it does not, 2 when not checkable."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser("check", help="is verify.md well formed and about the current commit, spec and tests")
    chk.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    chk.add_argument("--pr", action="store_true", help="also refuse a fail; cannot tell may open a pull request")
    sel = commands.add_parser("seal", help="after the verifier wrote verify.md: bind its table into the stamp line")
    sel.add_argument("spec_dir", help="the spec folder in the specs repo")
    stp = commands.add_parser("stamp", help="print the header line verify.md must carry for the current candidate")
    cis = commands.add_parser("ci", help="judge a pull request from a specs checkout and a production clone, in CI")
    cis.add_argument("--specs", required=True, help="a checkout of the specs repo")
    cis.add_argument("--production", required=True, help="a clone of the production repo that has the commit")
    cis.add_argument("--head", required=True, help="the full 40-character commit the pull request points at")
    cis.add_argument("--spec-folder", help="the spec folder, relative to --specs")
    cis.add_argument("--branch",
                     help="instead of --spec-folder: the pull request branch, loop/[feature] or loop/NNN-slug")
    cis.add_argument("--production-key", help="with --branch: the key a project folder's .production-key holds")
    cis.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    cis.set_defaults(run=ci)
    for name, text in (("stamp-folder", "the header line for a folder-mode record"),
                       ("check-folder", "is a folder-mode verify.md about the latest snapshot")):
        fold = commands.add_parser(name, help=text)
        fold.add_argument("spec_dir", help="the spec folder")
        fold.add_argument("--folder", required=True, help="the plain project folder in folder mode")
        fold.add_argument("--anchor", help="the head hash you kept (folder_backend.py head); required")
        fold.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    for sub in (chk, stp):
        sub.add_argument("spec_dir", help="the spec folder in the specs repo")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as refused:
        if refused.code and (sys.argv[1:] if argv is None else list(argv))[:1] == ["ci"]:
            print(summary("could not judge:", "the arguments were not understood"))
        raise
    if args.command == "ci":
        return args.run(args)
    if args.command in ("stamp-folder", "check-folder"):
        import verify_folder
        return verify_folder.run(args)
    try:
        if args.command == "seal":
            print(seal(args.spec_dir))
            return 0
        if args.command == "stamp":
            print(stamp_line(args.spec_dir, args.repo))
            return 0
        found = findings(args.spec_dir, args.repo, args.merge, args.pr)
    except (CannotCheck, CannotJudge) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify record: REFUSED ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    print("verify record: pass" + (" to merge" if args.merge else "") + f" ({READ_AS_WRITTEN})")
    if repeat_state(args.spec_dir, args.repo)[1]:
        print("repeat new tests: no new test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
