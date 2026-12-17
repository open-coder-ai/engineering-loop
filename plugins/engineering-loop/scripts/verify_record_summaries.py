"""The runner-summary patterns and counters that ran_verdict reads; moved out of verify_record.py unchanged."""
import re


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
EXIT = re.compile(r"\b(?:exit(?:ed)?(?:\s+with)?(?:[\s_]*(?:status|code))?|return(?:ed)?(?:[\s_]*(?:status|code))?"
                  r"|returncode|rc|status)\s*[:=]?\s*(-?\d+)\b")
OUT_OF = (re.compile(r"\b(\d+)\s+(?:tests?\s+|specs?\s+|examples?\s+)?(?:passed|passing|pass)\s+(?:out\s+)?of"
                     r"\s+(\d+)\b"),
          re.compile(r"\b(\d+)\s*(?:/|of|out\s+of)\s*(\d+)\s+(?:tests?\s+|specs?\s+|examples?\s+)?pass(?:ed|ing)?\b"))
FAILURE_TOKEN = re.compile(rf"\b(?:{BAD}|{FAILURE_WORDS})\b")
OK_WORD = re.compile(r"(?<!not )\bok\b")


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
