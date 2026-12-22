"""Why a 'Ran and passed' cell is not evidence of a pass: the runner summaries it is read against."""
import re
import unicodedata

from verify_record_runners import read_runners
from verify_record_summaries import (
    BUN_RAN, BUN_ZERO_FAIL, CARGO, COUNT_AFTER, COUNT_BEFORE, EXIT, FAILURE_TOKEN, FAILURE_WORD, GO_OK, GRADLE_BUILD,
    GRADLE_TEST, MAVEN, NEGATED, OK_WORD, OUT_OF, PASSED_COUNT, RAN_COUNT, RUN_COUNT, SKIPPED_COUNT, SUITES, UNEXPECTED,
    WRONG, ZERO_FAILURE, ZERO_TESTS, cargo_total, case_passes, maven_total, numbers, unittest_passes, unittest_total,
)


def plain(cell):
    """Return the cell as a person reads it: invisible characters and accents dropped; None if a word mixes alphabets.

    So 'fai<zero-width space>led' reads as 'failed'. A word with Latin and other letters together ('fаiled' with a
    Cyrillic 'а') is a spoofed word, so the cell is not read as a pass (the caller refuses it).
    """
    kept = "".join(char for char in unicodedata.normalize("NFD", cell)
                   if unicodedata.category(char) not in ("Cf", "Mn", "Me", "Cc", "Co", "Cn") or char in "\t\n\r")
    for word in kept.split():
        letters = [char for char in word if char.isalpha()]
        if any(char.isascii() for char in letters) and not all(char.isascii() for char in letters):
            return None
    return kept


def ran_verdict(cell):
    """Return why a 'Ran and passed' cell is not evidence of a pass, or None when it is; a count is needed."""
    cell = plain(cell)
    if cell is None:
        return "a word in it mixes letters of two alphabets, so it may not say what it seems to"
    text = " ".join(cell.strip().lower().split())
    text = re.sub(r"^yes\b[\s,:;.-]*", "", text)
    text, others, why = read_runners(text)
    if why:
        return why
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
    if any(int(found) < int(whole) for pattern in OUT_OF for found, whole in pattern.findall(text)):
        return "it says fewer tests passed than ran"
    exits = [int(code) for code in EXIT.findall(text)] if any(
        mark in text for mark in ("exit", "return", "rc", "status")) else []
    if any(code != 0 for code in exits):
        return "it names a nonzero exit status"
    cases, without = case_passes(text) if "passed" in text and "::" in text else (0, text)
    goes = len(GO_OK.findall(text)) if "ok" in text else 0
    go_replaced = "ok" in without and GO_OK.search(without) is not None
    text = GO_OK.sub(" ", without) if go_replaced else without
    filtered = not (cargo or maven or units or cases or go_replaced or others)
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
    total = (passed[0] if passed else 0) + cases + (1 if goes and not passed else 0) + cargo + maven + gradle + others
    if ran and not passed and not cases:
        total = ran[0] - (skipped[0] if skipped else 0)
    elif ran and passed and ran[0] != passed[0] + (skipped[0] if skipped else 0):
        return "its summaries disagree"
    if total >= 1:
        return None
    if ran or skipped or passed:
        return "no test passed (all were skipped, or none ran)"
    return "no test count found; say what ran: the runner's summary line"
