"""The summaries of PHPUnit, CTest, Minitest, XCTest, ExUnit, go and bats that ran_verdict reads.

Each reader takes the lowercased, single-spaced cell and returns (the cell without what it read, the tests that
passed, why it is no pass). A summary that ran nothing, skipped everything or counts a failure gives a why.
"""
import re

from verify_record_summaries import (COUNT_AFTER, COUNT_BEFORE, EXIT, NEGATED, OUT_OF, PASSED_COUNT, SKIPPED_COUNT,
                                     numbers)

NONE = "no test passed (all were skipped or excluded, or none ran)"
FAILED = "it reports a failure or error count"
PHPUNIT_OK = re.compile(r"\bok \((\d+) tests?, \d+ assertions?\)")
PHPUNIT = re.compile(r"\btests: (\d+), assertions: (\d+)((?:, (?:phpunit )?[a-z]+: \d+)*)")
PHPUNIT_PART = re.compile(r"([a-z]+): (\d+)")
CTEST = re.compile(r"\b(\d+)% tests passed, (\d+) tests failed out of (\d+)\b")
CTEST_LINES = re.compile(r"\bstart +\d+: \S+|\b\d+/\d+ test +#\d+: \S+ \.* *(?:\*\*\*)?(?:passed|skipped|not run "
                         r"\(disabled\)) +[\d.]+ sec\b|\bthe following tests did not run:|\b\d+ - \S+ "
                         r"\((?:skipped|disabled)\)")
MINITEST = re.compile(r"\b(\d+) runs, \d+ assertions, (\d+) failures(?:, (\d+) errors)?(?:, (\d+) skips)?")
XCTEST = re.compile(r"\bexecuted (\d+) tests?, with (?:(\d+) tests? skipped and )?(\d+) failures?"
                    r"(?: \((\d+) unexpected\))?(?: in [\d.]+ \([\d.]+\) seconds)?")
EXUNIT = re.compile(r"\b(?:(\d+) doctests?, )?(?:(\d+) propert(?:y|ies), )?(\d+) tests?, (\d+) failures?\b"
                    r"((?:, \d+ (?:excluded|skipped|invalid))*)(?: \((\d+) excluded\))?")
GO = re.compile(r"(?<!\S)--- (pass|fail|skip): \S+ \([\d.]+s\)")
GO_RUN = re.compile(r"=== (?:run|pause|cont) +\S+")
TAP = re.compile(r"(?:1\.\.[1-9]\d* )?ok [1-9]\d* \S.*")
TAP_DOUBT = re.compile(r"\bnot ok\b|# ?(?:skip|todo)\b|\bbut\b")


def phpunit_count(tests, assertions, rest, text):
    """Return the passes of one 'Tests: N, Assertions: M, ...' line, or None for a failure or error."""
    parts = {name: int(value) for name, value in PHPUNIT_PART.findall(rest)}
    if parts.get("errors") or parts.get("failures") or "failures!" in text or "errors!" in text:
        return None
    empty = not int(assertions) and (parts.get("warnings") or parts.get("risky"))
    return 0 if empty else int(tests) - parts.get("skipped", 0) - parts.get("incomplete", 0)


def ctest_count(percent, failed, total, text):
    """Return the passes of 'P% tests passed, F tests failed out of N', less the listed skips."""
    return None if int(percent) != 100 or int(failed) else int(total) - text.count("(skipped)")


def minitest_count(runs, failures, errors, skips, _):
    """Return the passes of 'R runs, A assertions, F failures, E errors, S skips'."""
    return None if int(failures) or int(errors or 0) else int(runs) - int(skips or 0)


def xctest_count(ran, skipped, failures, unexpected, _):
    """Return the passes of 'Executed N tests, with [S tests skipped and] F failures'."""
    return None if int(failures) or int(unexpected or 0) else int(ran) - int(skipped or 0)


def exunit_count(doctests, properties, tests, failures, more, excluded, _):
    """Return the passes of '[D doctests, ][P properties, ]N tests, F failures[, S skipped]'."""
    left = {name: int(value) for value, name in re.findall(r"(\d+) (excluded|skipped|invalid)", more)}
    if int(failures) or left.get("invalid"):
        return None
    return (int(doctests or 0) + int(properties or 0) + int(tests) - left.get("skipped", 0) - left.get("excluded", 0)
            - int(excluded or 0))


# (the summary, the passes of one match, how several matches add up, what else it replaces, the words for no tests)
SUMMARIES = (
    (PHPUNIT_OK, lambda tests, _: int(tests), max, None, "no tests executed"),
    (PHPUNIT, phpunit_count, max, None, None),
    (CTEST, ctest_count, max, CTEST_LINES, "no tests were found"),
    (MINITEST, minitest_count, sum, None, None),
    (XCTEST, xctest_count, max, None, None),  # each suite level repeats its totals
    (EXUNIT, exunit_count, sum, None, None),
)


def summary(text, pattern, count, total, also, nothing):
    """Read one kind of summary line: return (the cell without it, its passes, why it is no pass)."""
    if nothing and nothing in text:
        return text, 0, NONE
    passes = [count(*((found,) if isinstance(found, str) else found), text) for found in pattern.findall(text)]
    if not passes:
        return text, 0, None
    if None in passes:
        return text, 0, FAILED
    if total(passes) < 1:
        return text, 0, NONE
    text = pattern.sub(" ", text)
    return also.sub(" ", text) if also else text, total(passes), None


def go_lines(text):
    """Read the '--- PASS: Name (0.00s)' lines of go test -v."""
    if "no tests to run" in text:
        return text, 0, NONE
    states = GO.findall(text)
    if "fail" in states:
        return text, 0, FAILED
    if states and "pass" not in states:
        return text, 0, NONE
    return GO_RUN.sub(" ", GO.sub(" ", text)) if states else text, states.count("pass"), None


def bats(text):
    """Read a cell that is TAP: 'ok 1 the test's name'; the name may hold any word, but no count of failures."""
    if text.startswith(("not ok ", "1..0")):
        return text, 0, FAILED if text.startswith("not ok") else NONE
    if not TAP.fullmatch(text):
        return text, 0, None
    counted = [int(found.group(1).replace("no", "0")) for found in COUNT_BEFORE.finditer(text)]
    counted += [int(found) for found in COUNT_AFTER.findall(text)] + [int(found) for found in EXIT.findall(text)]
    short = any(int(found) < int(whole) for pattern in OUT_OF for found, whole in pattern.findall(text))
    counted += numbers(SKIPPED_COUNT, text) + [1 for count in numbers(PASSED_COUNT, text) if not count]
    if TAP_DOUBT.search(text) or NEGATED.search(text) or any(counted) or short:
        return text, 0, "its TAP line reports a skip, a failure or a run that did not pass"
    return "", 1, None


def read_runners(text):
    """Return (the cell without the summaries read here, their passes, why it is no pass)."""
    text, total, why = bats(text)
    for kind in SUMMARIES:
        if not why:
            text, passes, why = summary(text, *kind)
            total += passes
    if not why:
        text, passes, why = go_lines(text)
        total += passes
    return text, 0 if why else total, why
