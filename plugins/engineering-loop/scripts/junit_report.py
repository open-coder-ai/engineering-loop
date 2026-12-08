"""Read the JUnit XML reports a run wrote in a verify checkout and print one count line the verifier quotes.

The report is written by the code under test, so it is read as hostile: it must lie in a checkout that
verify_checkout.py prepare recorded, at its recorded commit, under a root build-output folder (build/, target/,
dist/), untracked at the commit, not older than the checkout's marker, and reached with no symbolic link. It is read
under a byte cap and a deadline, and parsed by expat with every DOCTYPE and entity declaration refused.

Each `testcase` whose ancestors are all `testsuite` or `testsuites` is one case. Its direct children give its outcome,
the worst winning: `error` or Surefire's `rerunError` is an error; `failure` or `rerunFailure` is a fail; `skipped`
is skipped; a case with only Surefire's `flakyFailure` or `flakyError` passed on a rerun, as Surefire counts it, and
is passed and also counted as flaky; a case with none of these passed. Anything deeper, such as a `<failure>` inside
`<system-out>`, is text.

Each `testsuite`, and the `testsuites` root, is checked against its cases, or the report cannot be told. Each of
`tests`, `skipped`, and `failures` plus `errors` must equal its count over all cases beneath it (bun, Surefire,
Gradle, pytest, jest) or over its direct children, where a nested suite counts once when it holds a case of that kind
and an empty suite never counts (node). `failures` plus `errors` may also count the `<failure>` and `<error>` elements
beneath (pytest writes each failing subtest as one more in its case). A failure beneath always fails the report,
whichever reading the totals take. Measured on real reports, two runners' defaults differ: pytest counts subtests in
`tests` but writes none as a case, so a suite named `pytest` may count more; jest-junit writes a todo as a bare case
outside `tests` with `time="0"`, so under a jest-junit root (named `jest tests`, or whatever `suiteName` says: it is
told by its attributes, `name tests failures errors time` and no others) a suite may count fewer by at most its bare
cases, and that many are counted as skipped, not passed. A named case in such a suite is told from its own element: a
bare case with a time above zero is a passed test (a todo never has one), one with time 0 may be a todo and cannot be
told. Surefire writes only the last rerun's totals on a suite that held a rerun, so there they may also fall short; a
jest report has no rerun element, so under jest that allowance is not taken.

A report shows only what the runner wrote: a test file that failed to load can be missing from it (jest). The line is
evidence of a pass only together with the runner's own exit status 0: pass it with --runner-exit, and the line names
it; any other status makes the line a fail whatever the report says.

Exit 0: at least one case passed, none failed or errored, and the runner's exit status, if given, is 0. Exit 1: a
fail or error, no case passed, a named case did not pass, or a nonzero runner exit status. Exit 2: cannot check (the
checkout or a report was refused or could not be read).
"""
import argparse
import fnmatch
import hashlib
import os
import re
import select
import stat
import sys
import time
import xml.parsers.expat

import verify_checkout
from loop_md import build_output_patterns, console_replace

MAX_REPORT_BYTES = 32 * 1024 * 1024
READ_SECONDS = 5
PARSE_SECONDS = 10
PARSE_CHUNK = 256 * 1024
MAX_DEPTH = 1000
MAX_DIGITS = 9
LIST_SECONDS = 5
MAX_ENTRIES = 100000
MAX_REPORTS = 10000
PREFIX = "junit xml:"
ROOTS = ("testsuites", "testsuite")
ERRORS = ("error", "rerunError")
FAILS = ("failure", "rerunFailure")
FLAKY = ("flakyFailure", "flakyError")
RERUN = ERRORS[1:] + FAILS[1:] + FLAKY
OUTCOMES = ("error", "fail", "skipped", "flaky", "pass")
MAGIC = "*?["
JEST_ROOT = ["name", "tests", "failures", "errors", "time"]
DIGEST = "bcdfghjklmnpqrst"
TIME = re.compile(r"[0-9]*\.?[0-9]*(?:[eE][+-]?[0-9]+)?")


class Refused(Exception):
    """A checkout or report that is not evidence; the message is the reason, fit for one line."""


def printable(text):
    """Return text with every control character replaced, so a name or path stays on its one line."""
    return "".join(char if char.isprintable() else "?" for char in text)


def excerpt(text, limit=80):
    """Return a path or name for a printed line: ASCII letters and / . _ - only, every other character made _.

    With no digit of any script, no space, colon or bracket it can form no count, case or `ok` form that ran_verdict
    reads as a pass (`x 3 passed.xml` prints `x___passed.xml`, `t.py::test_a passed` prints `t.py__test_a_passed`).
    """
    shown = re.sub(r"[^A-Za-z/._-]", "_", text)
    return shown if len(shown) <= limit else shown[:limit] + "..."


def named(name):
    """Return a case name for a printed line: its cleaned form and 8 letters of a digest of the exact name.

    The cleaned form cannot tell `test_p[1]` from `test_p[2]`; the digest, made of consonants only so it holds no
    digit, word or `ok`, can. A case that is not in the report prints the digest of the name asked for.
    """
    digest = hashlib.sha256(name.encode("utf-8", "backslashreplace")).digest()[:4]
    return f"{excerpt(name)} ({''.join(DIGEST[byte >> 4] + DIGEST[byte & 15] for byte in digest)})"


def positive(attributes):
    """Say whether a case's `time` is a number above zero; absent, zero or unreadable is not."""
    value = (attributes.get("time") or "").strip()
    try:
        return TIME.fullmatch(value) is not None and float(value) > 0
    except ValueError:
        return False


def check_checkout(checkout):
    """Return (real path, recorded commit, marker mtime) of a checkout prepare recorded; Refused otherwise."""
    real = os.path.realpath(checkout)
    try:
        entry = verify_checkout.read_record().get(real)
    except SystemExit:
        raise Refused("the checkout record cannot be read") from None
    if not isinstance(entry, dict) or not isinstance(entry.get("token"), str):
        raise Refused("not a checkout this machine's verify_checkout.py prepared")
    marker = verify_checkout.marker_path(real)
    if os.path.islink(marker) or not os.path.isfile(marker):
        raise Refused("it has no verify checkout marker")
    try:
        commit, token = verify_checkout.recorded_commit(real)
    except SystemExit:
        raise Refused("its verify checkout marker cannot be read") from None
    if token != entry["token"]:
        raise Refused("it does not carry the token prepare recorded")
    head = verify_checkout.git(real, "rev-parse", "HEAD")
    if head.returncode != 0 or head.stdout.strip() != commit:
        raise Refused(f"HEAD is not the recorded commit {commit}")
    return real, commit, os.stat(marker).st_mtime_ns


def pattern_parts(pattern, roots):
    """Return a report pattern's segments; Refused unless it is relative and starts at a root build-output folder."""
    text = pattern.replace(os.sep, "/") if os.sep != "/" else pattern
    parts = [part for part in text.split("/") if part]
    if text.startswith("/") or os.path.isabs(pattern) or os.path.splitdrive(pattern)[0]:
        raise Refused("a report path must be relative to the checkout")
    if not parts or any(part in (".", "..") for part in parts):
        raise Refused("a report path may not hold . or .. segments")
    if parts[0] not in roots:
        raise Refused("a report must be under " + ", ".join(name + "/" for name in roots))
    if len(parts) < 2:
        raise Refused("name the report files, not the whole folder")
    return parts


class Walk:
    """Match report patterns inside a checkout without following a link, under an entry cap and a deadline."""

    def __init__(self, real):
        self.real, self.entries, self.deadline = real, 0, time.monotonic() + LIST_SECONDS

    def spend(self):
        """Count one directory entry or lookup; Refused past the cap or the deadline."""
        self.entries += 1
        if self.entries > MAX_ENTRIES:
            raise Refused(f"the report paths reach over {MAX_ENTRIES} entries")
        if time.monotonic() > self.deadline:
            raise Refused(f"listing the report paths took over {LIST_SECONDS} s")

    def listing(self, rel):
        """Return [(name, lstat)] of a folder's entries; empty when it is gone or not a folder."""
        try:
            with os.scandir(os.path.join(self.real, *rel)) as entries:
                found = []
                for entry in entries:
                    self.spend()
                    found.append((entry.name, entry.stat(follow_symlinks=False)))
                return found
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as error:
            raise Refused(f"{excerpt('/'.join(rel))} cannot be listed: {error.strerror}") from None

    def lookup(self, rel, name):
        """Return [(name, lstat)] for one named entry, empty when absent."""
        self.spend()
        try:
            return [(name, os.lstat(os.path.join(self.real, *rel, name)))]
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as error:
            raise Refused(f"{excerpt('/'.join([*rel, name]))} cannot be read: {error.strerror}") from None

    def match(self, parts):
        """Return the relative paths of the regular files a pattern matches; Refused for a link or other file.

        `**` matches zero or more folders and, last, every file beneath; a link it passes is not followed. A link
        or a file that is not regular, where the pattern would take it as a report, is refused.
        """
        found, stack = {}, [((), 0)]
        while stack:
            rel, index = stack.pop()
            segment, last = parts[index], index == len(parts) - 1
            if segment == "**" and not last:
                stack.append((rel, index + 1))
                stack += [((*rel, name), index) for name, info in self.listing(rel) if stat.S_ISDIR(info.st_mode)]
                continue
            exact = segment != "**" and not any(char in segment for char in MAGIC)
            for name, info in self.lookup(rel, segment) if exact else self.listing(rel):
                path = "/".join([*rel, name])
                if segment != "**" and not fnmatch.fnmatchcase(name, segment):
                    continue
                if stat.S_ISLNK(info.st_mode):
                    raise Refused(f"{excerpt(path)} is a symbolic link")
                if stat.S_ISDIR(info.st_mode):
                    if segment == "**":
                        stack.append(((*rel, name), index))
                    elif not last:
                        stack.append(((*rel, name), index + 1))
                    elif exact:
                        raise Refused(f"{excerpt(path)} is a folder, not a report")
                elif not last:
                    continue
                elif not stat.S_ISREG(info.st_mode):
                    raise Refused(f"{excerpt(path)} is not a regular file")
                else:
                    found[path] = True
            if len(found) > MAX_REPORTS:
                raise Refused(f"the report paths match over {MAX_REPORTS} files")
        return list(found)


def committed(real, commit, roots):
    """Return the paths the recorded commit has under the root build-output folders."""
    result = verify_checkout.git(real, "--literal-pathspecs", "ls-tree", "-r", "-z", "--name-only", commit, "--",
                                 *roots)
    if result.returncode != 0:
        raise Refused("git cannot list the recorded commit")
    return {name for name in result.stdout.split("\0") if name}


def read_report(real, path):
    """Return a regular file's bytes, read without following a link, under the cap and the deadline."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    full = os.path.join(real, *path.split("/"))
    try:
        before = os.lstat(full)
        descriptor = os.open(full, flags)
    except OSError as error:
        raise Refused(f"it cannot be opened: {error.strerror}") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino):
            raise Refused("it is not a regular file")
        if info.st_size > MAX_REPORT_BYTES:
            raise Refused(f"it is over {MAX_REPORT_BYTES // 1024 // 1024} MiB")
        chunks, size, deadline = [], 0, time.monotonic() + READ_SECONDS
        while size <= MAX_REPORT_BYTES:
            try:
                chunk = os.read(descriptor, min(1 << 20, MAX_REPORT_BYTES + 1 - size))
            except BlockingIOError:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([descriptor], [], [], left)[0]:
                    raise Refused(f"no data within {READ_SECONDS} s") from None
                continue
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if time.monotonic() > deadline:
                raise Refused(f"it was not read within {READ_SECONDS} s")
    except OSError as error:
        raise Refused(f"it cannot be read: {error.strerror}") from None
    finally:
        os.close(descriptor)
    if size > MAX_REPORT_BYTES:
        raise Refused(f"it is over {MAX_REPORT_BYTES // 1024 // 1024} MiB")
    return b"".join(chunks)


def refuse_declaration(*_):
    """Refuse a DOCTYPE, an entity declaration or an external entity: a report never needs one."""
    raise Refused("it has a DOCTYPE or entity declaration")


def outcome(children):
    """Return a case's outcome from the names of its direct children, the worst winning."""
    names = set(children)
    if names & set(ERRORS):
        return "error"
    if names & set(FAILS):
        return "fail"
    if "skipped" in names:
        return "skipped"
    return "flaky" if names & set(FLAKY) else "pass"


def count(attributes, name):
    """Return a suite attribute as a count, None when absent; Refused when it is not a whole number."""
    value = attributes.get(name)
    if value is None:
        return None
    digits = value.strip()
    if not digits or len(digits) > MAX_DIGITS or any(char not in "0123456789" for char in digits):
        raise Refused(f"cannot tell: a {attributes['@']}'s {name} is not a count ({len(value)} characters)")
    return int(digits)


class Frame:
    """An open element: a suite with its counts beneath and direct, a case with its children's names, or text."""

    def __init__(self, kind, name, attributes):
        self.kind, self.name, self.attributes, self.children, self.reran = kind, name, attributes, [], False
        if kind == "suite":
            self.beneath = dict.fromkeys(OUTCOMES, 0)
            self.direct = dict.fromkeys(OUTCOMES, 0)
            self.members = self.marks = self.todo = self.passed = self.bare = 0
            self.held = {}


def check_suite(frame, jest):
    """Refuse a suite whose totals agree with no reading of its cases (see the module); return its jest todos.

    A jest report holds no rerun element, so the rerun allowance is not taken under jest: a crafted one cannot wave
    a shortfall through before the todo rule has counted it.
    """
    attributes = {**frame.attributes, "@": frame.name}
    tests, failures, errors, skipped = (count(attributes, name) for name in ("tests", "failures", "errors",
                                                                             "skipped"))
    beneath, direct = frame.beneath, frame.direct
    pytest = frame.name == "testsuite" and frame.attributes.get("name") == "pytest"
    total = sum(beneath.values())
    told = [("failures plus errors", None if failures is None and errors is None else (failures or 0) + (errors or 0),
             (beneath["fail"] + beneath["error"], direct["fail"] + direct["error"], frame.marks)),
            ("skipped", skipped, (beneath["skipped"], direct["skipped"])),
            ("tests", tests, (total, frame.members))]
    todo = 0
    for name, said, readings in told:
        if said is None or said in readings or (frame.reran and not jest and said < readings[0]):
            continue
        if name == "tests" and pytest and said > total:
            continue
        if name == "tests" and jest and said < total:
            todo = total - frame.todo - said
            if 0 <= todo <= frame.passed:
                continue
        raise Refused(f"cannot tell: a {frame.name} says {name} {said}, its cases count {readings[0]}")
    return todo


def parse(data, names=()):
    """Return ({name: [outcome counts, uncertain]}, (outcome counts, jest todos)); Refused when it is not a report.

    The first holds one entry per name asked for, counting the cases whose name or classname.name it is, so memory
    does not grow with the report. A name is uncertain when a case it matched may be a jest todo: a bare case with no
    time above zero in a suite whose `tests` falls short (every bare case, when the shortfall is more than those).
    Linear in the input: each start tag looks only at the innermost open element. Nesting deeper than MAX_DEPTH or
    parsing past PARSE_SECONDS is refused.
    """
    parser = xml.parsers.expat.ParserCreate()
    parser.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = refuse_declaration
    parser.EntityDeclHandler = refuse_declaration
    parser.UnparsedEntityDeclHandler = refuse_declaration
    parser.ExternalEntityRefHandler = refuse_declaration
    wanted = set(names)
    found = {name: [dict.fromkeys(OUTCOMES, 0), False] for name in wanted}
    stack, dialect, todos = [], {"jest": False}, [0]
    totals = dict.fromkeys(OUTCOMES, 0)

    def start(name, attributes):
        if not stack and name not in ROOTS:
            raise Refused(f"its root is <{excerpt(name, 40)}>, not testsuites or testsuite")
        if not stack:
            dialect["jest"] = name == "testsuites" and (attributes.get("name") == "jest tests" or
                                                        list(attributes) == JEST_ROOT)
        if len(stack) >= MAX_DEPTH:
            raise Refused(f"its elements nest deeper than {MAX_DEPTH}")
        top = stack[-1] if stack else None
        if top is None or top.kind == "suite":
            kind = "case" if name == "testcase" else "suite" if name in ROOTS else "text"
        else:
            kind = "text"
            if top.kind == "case":
                top.children.append(name)
        stack.append(Frame(kind, name, attributes))

    def end(_name):
        frame = stack.pop()
        parent = stack[-1] if stack else None
        if frame.kind == "case":
            result = outcome(frame.children)
            classname, name = frame.attributes.get("classname", ""), frame.attributes.get("name", "")
            totals[result] += 1
            zero = result == "pass" and not positive(frame.attributes)
            if result == "pass":
                parent.passed += 1
                parent.bare += zero
            if wanted:
                for asked in {name, f"{classname}.{name}" if classname else name} & wanted:
                    found[asked][0][result] += 1
                    if result == "pass":
                        parent.held.setdefault(asked, [0, 0])[0 if zero else 1] += 1
            parent.beneath[result] += 1
            parent.direct[result] += 1
            parent.members += 1
            parent.marks += sum(1 for child in frame.children if child in ("failure", "error"))
            parent.reran = parent.reran or bool(set(frame.children) & set(RERUN))
        elif frame.kind == "suite":
            todo = check_suite(frame, dialect["jest"])
            if todo:
                todos[0] += todo
                for asked, (zero, above) in frame.held.items():
                    found[asked][1] = found[asked][1] or zero > 0 or (above > 0 and todo > frame.bare)
            if parent is not None:
                for key, value in frame.beneath.items():
                    parent.beneath[key] += value
                held = sum(frame.beneath.values())
                parent.direct["fail"] += 1 if frame.beneath["fail"] + frame.beneath["error"] else 0
                parent.direct["skipped"] += 1 if frame.beneath["skipped"] else 0
                parent.members += 1 if held else 0
                parent.marks += frame.marks
                parent.todo += frame.todo + todo
                parent.reran = parent.reran or frame.reran

    parser.StartElementHandler, parser.EndElementHandler = start, end
    deadline = time.monotonic() + PARSE_SECONDS
    try:
        for offset in range(0, len(data), PARSE_CHUNK):
            parser.Parse(data[offset:offset + PARSE_CHUNK], False)
            if time.monotonic() > deadline:
                raise Refused(f"it was not parsed within {PARSE_SECONDS} s")
        parser.Parse(b"", True)
    except xml.parsers.expat.ExpatError as error:
        raise Refused(f"it is not well-formed XML ({xml.parsers.expat.ErrorString(error.code)}, "
                      f"line {error.lineno})") from None
    except (ValueError, LookupError, UnicodeError) as error:
        raise Refused(f"its encoding cannot be read ({error.__class__.__name__})") from None
    return found, (totals, todos[0])


def tally(outcomes, todo=0):
    """Return (passed, failed, errors, skipped, flaky) of {outcome: count}; a flaky case is also passed.

    `todo` bare cases that were jest todos move from passed to skipped: a todo is not a passed test.
    """
    flaky = outcomes["flaky"]
    return (outcomes["pass"] + flaky - todo, outcomes["fail"], outcomes["error"], outcomes["skipped"] + todo, flaky)


def line(label, counts, reports, digest, runner_exit=None):
    """Return the fixed count line the verifier quotes; it names the runner's exit status, or that none was given."""
    passed, failed, errors, skipped, flaky = counts
    status = "not given" if runner_exit is None else str(runner_exit)
    return (f"{PREFIX} {label}{passed} passed, {failed} failed, {errors} errors, {skipped} skipped, {flaky} flaky, "
            f"runner exit status {status} ({reports} reports, sha256 {digest[:12]})")


def good(counts, runner_exit=None):
    """Say whether counts are a pass: at least one passed, none failed or errored, and no nonzero runner status."""
    return counts[0] >= 1 and counts[1] == 0 and counts[2] == 0 and runner_exit in (None, 0)


def gather(checkout, patterns):
    """Return ({path: bytes}, refusals) for the reports the patterns name; refusals are (path, reason)."""
    real, commit, marker_time = check_checkout(checkout)
    roots = [pattern.rstrip("/") for pattern in build_output_patterns()[1] if not any(c in pattern for c in MAGIC)]
    walk, paths, refusals = Walk(real), {}, []
    for pattern in patterns:
        try:
            matched = walk.match(pattern_parts(pattern, roots))
        except Refused as reason:
            refusals.append((pattern, str(reason)))
            continue
        if not matched:
            refusals.append((pattern, "no report matches"))
        paths.update(dict.fromkeys(matched))
    tracked = committed(real, commit, roots) if paths else set()
    reports = {}
    for path in sorted(paths):
        try:
            if path in tracked:
                raise Refused("it is tracked at the commit, so the run did not write it")
            if os.lstat(os.path.join(real, *path.split("/"))).st_mtime_ns < marker_time:
                raise Refused("it is older than the checkout, so this run did not write it")
            if not verify_checkout.inside(os.path.join(real, *path.split("/")), real):
                raise Refused("it resolves outside the checkout")
            reports[path] = read_report(real, path)
        except Refused as reason:
            refusals.append((path, str(reason)))
    return reports, refusals


def report(checkout, patterns, names=(), runner_exit=None):
    """Print the count line (and one per named case) or the cannot-check lines; return the exit status."""
    try:
        reports, refusals = gather(checkout, patterns)
    except Refused as reason:
        print(f"{PREFIX} cannot check {excerpt(checkout)}: {reason}")
        return 2
    asked = {name: [dict.fromkeys(OUTCOMES, 0), False] for name in names}
    todo, totals = 0, dict.fromkeys(OUTCOMES, 0)
    for path, data in reports.items():
        try:
            found, (seen, todos) = parse(data, names)
        except Refused as reason:
            refusals.append((path, str(reason)))
            continue
        todo += todos
        for key, value in seen.items():
            totals[key] += value
        for name, (outcomes, uncertain) in found.items():
            asked[name][1] = asked[name][1] or uncertain
            for key, value in outcomes.items():
                asked[name][0][key] += value
    if refusals:
        for path, reason in refusals:
            print(f"{PREFIX} cannot check {excerpt(path)}: {reason}")
        return 2
    digest = hashlib.sha256()
    for path in sorted(reports):
        digest.update(path.encode("utf-8", "surrogateescape") + b"\0" +
                      hashlib.sha256(reports[path]).hexdigest().encode("ascii") + b"\n")
    hexdigest, counts = digest.hexdigest(), tally(totals, todo)
    print(line("", counts, len(reports), hexdigest, runner_exit))
    status = 0 if good(counts, runner_exit) else 1
    for name in names:
        outcomes, uncertain = asked[name]
        if uncertain:
            print(f"{PREFIX} cannot check case {named(name)}: it may be a jest todo, a bare case outside tests")
            status = 2
            continue
        found = tally(outcomes)
        print(line(named(name) + ": ", found, len(reports), hexdigest, runner_exit))
        status = status if status == 2 else status or (0 if good(found, runner_exit) else 1)
    return status


def main(argv=None):
    """Read the reports named on the command line and print the count line; exit 0, 1 or 2 as the module says."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("checkout", help="the checkout verify_checkout.py prepare printed")
    parser.add_argument("reports", nargs="+", help="a report path or glob relative to the checkout, under "
                                                   "build/, target/ or dist/ (** for any folders)")
    parser.add_argument("--case", action="append", default=[], metavar="NAME",
                        help="also print a line for the cases with this name or classname.name")
    parser.add_argument("--runner-exit", type=int, action="append", metavar="N",
                        help="the runner's own exit status: a report is evidence of a pass only beside 0 (a test "
                             "file that failed to load can be missing from it); any other status makes the line a fail")
    args = parser.parse_args(argv)
    if args.runner_exit and len(args.runner_exit) > 1:
        print(f"{PREFIX} cannot check: --runner-exit is given more than once, so the runner's status is unclear")
        return 2
    return report(args.checkout, args.reports, args.case, args.runner_exit[0] if args.runner_exit else None)


if __name__ == "__main__":
    sys.exit(main())
