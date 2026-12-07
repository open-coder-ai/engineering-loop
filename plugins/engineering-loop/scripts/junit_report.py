"""Read the JUnit XML reports a run wrote in a verify checkout and print one count line the verifier quotes.

The report is written by the code under test, so it is read as hostile: it must lie in a checkout that
verify_checkout.py prepare recorded, at its recorded commit, under a root build-output folder (build/, target/,
dist/), untracked at the commit, not older than the checkout's marker, and reached with no symbolic link. It is read
under a byte cap and a deadline, and parsed by expat with every DOCTYPE and entity declaration refused.

Each `testcase` whose ancestors are all `testsuite` or `testsuites` is one case. Its direct children give its outcome,
the worst winning: `error` or Surefire's `rerunError` is an error; `failure` or `rerunFailure` is a fail; `skipped`
is skipped; a case with only Surefire's `flakyFailure` or `flakyError` passed on a rerun, as Surefire counts it, and
is passed and also counted as flaky; a case with none of these passed. Anything deeper, such as a `<failure>` inside
`<system-out>`, is text. Each `testsuite` that carries `tests`, `failures` plus `errors`, or `skipped` must agree
with the cases beneath it, or the report cannot be told. Surefire writes only the last rerun's totals on a suite
that held a rerun, so there those totals may only fall short of the counted cases.

Exit 0: at least one case passed and none failed or errored. Exit 1: a fail or error, no case passed, or a named
case did not pass. Exit 2: cannot check (the checkout or a report was refused or could not be read).
"""
import argparse
import fnmatch
import hashlib
import os
import select
import stat
import sys
import time
import xml.parsers.expat

import verify_checkout
from loop_md import build_output_patterns, console_replace

MAX_REPORT_BYTES = 8 * 1024 * 1024
READ_SECONDS = 5
LIST_SECONDS = 5
MAX_ENTRIES = 100000
MAX_REPORTS = 10000
PREFIX = "junit xml:"
ROOTS = ("testsuites", "testsuite")
ERRORS = ("error", "rerunError")
FAILS = ("failure", "rerunFailure")
FLAKY = ("flakyFailure", "flakyError")
RERUN = ERRORS[1:] + FAILS[1:] + FLAKY
RANK = {"error": 4, "fail": 3, "skipped": 2, "flaky": 1, "pass": 0}
MAGIC = "*?["


class Refused(Exception):
    """A checkout or report that is not evidence; the message is the reason, fit for one line."""


def printable(text):
    """Return text with every control character replaced, so a name or path stays on its one line."""
    return "".join(char if char.isprintable() else "?" for char in text)


def check_checkout(checkout):
    """Return (real path, recorded commit, marker mtime) of a checkout prepare recorded; Refused otherwise."""
    real = os.path.realpath(checkout)
    entry = verify_checkout.read_record().get(real)
    if not isinstance(entry, dict) or not isinstance(entry.get("token"), str):
        raise Refused("not a checkout this machine's verify_checkout.py prepared")
    marker = verify_checkout.marker_path(real)
    if os.path.islink(marker) or not os.path.isfile(marker):
        raise Refused("it has no verify checkout marker")
    commit, token = verify_checkout.recorded_commit(real)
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
            raise Refused(f"{'/'.join(rel)} cannot be listed: {error.strerror}") from None

    def lookup(self, rel, name):
        """Return [(name, lstat)] for one named entry, empty when absent."""
        self.spend()
        try:
            return [(name, os.lstat(os.path.join(self.real, *rel, name)))]
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as error:
            raise Refused(f"{'/'.join([*rel, name])} cannot be read: {error.strerror}") from None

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
                    raise Refused(f"{path} is a symbolic link")
                if stat.S_ISDIR(info.st_mode):
                    if segment == "**":
                        stack.append(((*rel, name), index))
                    elif not last:
                        stack.append(((*rel, name), index + 1))
                    elif exact:
                        raise Refused(f"{path} is a folder, not a report")
                elif not last:
                    continue
                elif not stat.S_ISREG(info.st_mode):
                    raise Refused(f"{path} is not a regular file")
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
    if not value.strip().isdigit() or not value.strip().isascii():
        raise Refused(f"cannot tell: a testsuite's {name} is {printable(value)[:20]!r}, not a count")
    return int(value.strip())


def check_suite(attributes, cases, reran):
    """Refuse a suite whose totals disagree with the cases beneath it; a reran suite's may only fall short."""
    tests, failures, errors, skipped = (count(attributes, name) for name in ("tests", "failures", "errors",
                                                                             "skipped"))
    told = {
        "tests": (tests, sum(cases.values())),
        "failures plus errors": (None if failures is None and errors is None else (failures or 0) + (errors or 0),
                                 cases["fail"] + cases["error"]),
        "skipped": (skipped, cases["skipped"]),
    }
    for name, (said, counted) in told.items():
        if said is None or said == counted or (reran and said < counted):
            continue
        raise Refused(f"cannot tell: a testsuite says {name} {said}, its cases count {counted}")


def parse(data):
    """Return [(classname, name, outcome)] of a report's cases; Refused when it is not a JUnit report."""
    parser = xml.parsers.expat.ParserCreate()
    parser.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = refuse_declaration
    parser.EntityDeclHandler = refuse_declaration
    parser.UnparsedEntityDeclHandler = refuse_declaration
    parser.ExternalEntityRefHandler = refuse_declaration
    cases, stack = [], []  # stack: [name, attributes, kind, children or counts, reran]

    def start(name, attributes):
        if not stack and name not in ROOTS:
            raise Refused(f"its root is <{printable(name)[:40]}>, not testsuites or testsuite")
        structural = all(frame[2] == "suite" for frame in stack)
        if structural and name == "testcase":
            stack.append([name, attributes, "case", [], False])
        elif structural and name in ROOTS:
            stack.append([name, attributes, "suite", dict.fromkeys(RANK, 0), False])
        else:
            if stack[-1][2] == "case":
                stack[-1][3].append(name)
            stack.append([name, attributes, "text", None, False])

    def end(_name):
        name, attributes, kind, data, reran = stack.pop()
        if kind == "case":
            result = outcome(data)
            cases.append((attributes.get("classname", ""), attributes.get("name", ""), result))
            data, reran = dict.fromkeys(RANK, 0), bool(set(data) & set(RERUN))
            data[result] = 1
        if kind == "suite" and name == "testsuite":
            check_suite(attributes, data, reran)
        if kind != "text" and stack:
            parent = stack[-1]
            for key, value in data.items():
                parent[3][key] += value
            parent[4] = parent[4] or reran

    parser.StartElementHandler, parser.EndElementHandler = start, end
    try:
        parser.Parse(data, True)
    except xml.parsers.expat.ExpatError as error:
        raise Refused(f"it is not well-formed XML ({xml.parsers.expat.ErrorString(error.code)}, "
                      f"line {error.lineno})") from None
    return cases


def tally(outcomes):
    """Return (passed, failed, errors, skipped, flaky) of a list of outcomes; a flaky case is also passed."""
    flaky = outcomes.count("flaky")
    return (outcomes.count("pass") + flaky, outcomes.count("fail"), outcomes.count("error"),
            outcomes.count("skipped"), flaky)


def line(label, counts, reports, digest):
    """Return the fixed count line the verifier quotes."""
    passed, failed, errors, skipped, flaky = counts
    return (f"{PREFIX} {label}{passed} passed, {failed} failed, {errors} errors, {skipped} skipped, {flaky} flaky "
            f"({reports} reports, sha256 {digest[:12]})")


def good(counts):
    """Say whether counts are a pass: at least one passed, none failed or errored."""
    return counts[0] >= 1 and counts[1] == 0 and counts[2] == 0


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


def report(checkout, patterns, names=()):
    """Print the count line (and one per named case) or the cannot-check lines; return the exit status."""
    try:
        reports, refusals = gather(checkout, patterns)
    except Refused as reason:
        print(f"{PREFIX} cannot check {printable(checkout)}: {reason}")
        return 2
    cases = []
    for path, data in reports.items():
        try:
            cases += parse(data)
        except Refused as reason:
            refusals.append((path, str(reason)))
    if refusals:
        for path, reason in refusals:
            print(f"{PREFIX} cannot check {printable(path)}: {reason}")
        return 2
    digest = hashlib.sha256()
    for path in sorted(reports):
        digest.update(path.encode("utf-8", "surrogateescape") + b"\0" +
                      hashlib.sha256(reports[path]).hexdigest().encode("ascii") + b"\n")
    hexdigest, counts = digest.hexdigest(), tally([result for _, _, result in cases])
    print(line("", counts, len(reports), hexdigest))
    status = 0 if good(counts) else 1
    for name in names:
        named = tally([result for classname, case, result in cases
                       if name in (case, f"{classname}.{case}" if classname else case)])
        print(line(printable(name) + ": ", named, len(reports), hexdigest))
        status = status or (0 if good(named) else 1)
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
    args = parser.parse_args(argv)
    return report(args.checkout, args.reports, args.case)


if __name__ == "__main__":
    sys.exit(main())
