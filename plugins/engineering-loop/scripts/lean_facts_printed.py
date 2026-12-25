"""What a test command prints of its tests when it names none in a report: how many passed, and which are red."""
import re

COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PREFIX = re.compile(r"(?m)^(?:[\w@/.-]+:[\w:-]+:|[\w.-]+ +\|) ?")  # who said a line, as turbo and compose write it
LONGEST = 200  # of a red test's name
BLIND = "was red before the change too, and it does not say which tests pass"
READ = 1_000_000  # of an output: its end, where a runner says how it went


def total(pattern, text, *groups):
    """Return the sums of a summary's numbers over every summary found, or None when there is none."""
    found = [[int(one[group] or 0) for group in groups] for one in re.finditer(pattern, text, re.M)]
    return [sum(column) for column in zip(*found)] if found else None


def words(line, *names):
    """Return how many a summary like "1 failed, 2 passed" gives of these kinds."""
    return sum(int(number) for number, name in re.findall(r"(\d+) ([a-z]+)", line.lower()) if name in names)


def mocha(text):
    """Read mocha's end: N passing, N pending, N failing, then each red test's titles down to a colon."""
    counts = total(r"^ +(\d+) passing\b.*$(?:\n +(\d+) pending$)?(?:\n +(\d+) failing$)?", text, 1, 3, 2)
    reds = [" ".join(one.group(1).split()) for one in
            re.finditer(r"^  \d+\) (\S[^\n]*(?:\n {4,}\S[^\n]*)*?):$", text[text.find(" failing"):], re.M)]
    return counts and (*counts, reds)


def ruby(text):
    """Read the end of minitest and test-unit."""
    counts = total(r"^(\d+) (?:runs|tests), \d+ assertions, (\d+) failures, (\d+) errors"
                   r"(?:, (\d+) (?:skips|pendings))?(?:, (\d+) omissions)?", text, 1, 2, 3, 4, 5)
    reds = re.findall(r"^ +\d+\) (?:Failure|Error):\n(\S.*?)(?: \[.*\])?:$", text, re.M)
    reds += re.findall(r"^(?:Failure|Error): (test\S*\(.+?\))", text, re.M)
    if not counts:
        return None
    every, failures, errors, *left = counts
    return every - failures - errors - sum(left), failures + errors, sum(left), reds


def rspec(text):
    """Read rspec's end and its list of failed examples; a line number moves, so the title names the example."""
    counts = total(r"^(\d+) examples?, (\d+) failures?(?:, (\d+) pending)?(?:, (\d+) errors? occurred)?", text,
                   1, 2, 3, 4)
    reds = [f"{file.removeprefix('./')} {title}" for file, title in
            re.findall(r"^rspec ['\"]?(\S+?\.rb)[\d:,\[\]]*['\"]? # (.+)$", text, re.M)]
    reds += re.findall(r"^An error occurred while loading (.+?\.rb)\b", text, re.M)
    return counts and (counts[0] - counts[1] - counts[2], counts[1] + counts[3], counts[2], reds)


def phpunit(text):
    """Read phpunit's end; it numbers its errors and its failures apart."""
    green = total(r"^OK \((\d+) tests?, ", text, 1)
    lines = re.findall(r"^Tests: (\d+), Assertions: \d+(.*)\.$", text, re.M)
    if not green and not lines:
        return None
    passed, failed, skipped = green[0] if green else 0, 0, 0
    for every, rest in lines:
        kinds = {name.lower(): int(number) for name, number in re.findall(r"(\w+): (\d+)", rest)}
        red = kinds.get("errors", 0) + kinds.get("failures", 0)
        left = kinds.get("skipped", 0) + kinds.get("incomplete", 0)
        passed, failed, skipped = passed + int(every) - red - left, failed + red, skipped + left
    return passed, failed, skipped, re.findall(r"^\d+\) (\S+::\S.*?)(?: with data .*)?$", text, re.M)


def jest(text):
    """Read jest's end; a file that did not load is one red name."""
    lines = re.findall(r"^Tests: +(.*\b\d+ total)$", text, re.M)
    if not lines:
        return None
    reds = [name for name in re.findall(r"^ +● (.+)$", text, re.M)
            if name not in ("Console", "Test suite failed to run") and not name.startswith("Cannot log after")]
    dead = re.findall(r"^FAIL (\S+).*\n\n? +● Test suite failed to run$", text, re.M)
    line = ", ".join(lines)
    return words(line, "passed"), words(line, "failed") + len(set(dead)), words(line, "skipped", "todo"), reds + dead


def vitest(text):
    """Read vitest's end; a file that did not load is one red name."""
    lines = re.findall(r"^ +Tests +(.+? \(\d+\)|no tests)$", text, re.M)
    if not lines:
        return None
    line, reds = " ".join(lines), re.findall(r"^ FAIL +(.+)$", text, re.M)
    dead = {name for name in reds if " > " not in name}
    return words(line, "passed"), words(line, "failed") + len(dead), words(line, "skipped", "todo"), reds


def pytest(text):
    """Read pytest's end, with or without its rule, and its short summary."""
    lines = re.findall(r"^(?:=+ )?(\d+ [a-z]+(?:, \d+ [a-z]+)*) in [\d.]+s", text, re.M)
    line = " ".join(lines)
    return (words(line, "passed", "xfailed", "xpassed"), words(line, "failed", "error", "errors"),
            words(line, "skipped"), re.findall(r"^(?:FAILED|ERROR) (\S+)(?: - .*)?$", text, re.M)) if lines else None


def unittest(text):
    """Read unittest's end; a failing sub-test is counted apart."""
    every = total(r"^Ran (\d+) tests? in", text, 1)
    if not every:
        return None
    line = " ".join(re.findall(r"^(?:FAILED|OK) \((.*)\)$", text, re.M))
    kinds = {}
    for name, number in re.findall(r"(\w[\w ]*)=(\d+)", line):
        kinds[name] = kinds.get(name, 0) + int(number)
    red, left = kinds.get("failures", 0) + kinds.get("errors", 0), kinds.get("skipped", 0)
    return max(every[0] - red - left, 0), red, left, re.findall(r"^(?:FAIL|ERROR): (.+)$", text, re.M)


def go(text):
    """Read `go test` as text: a package that is ok counts as one, a red test by its name."""
    green = re.findall(r"^ok +\t?\S+", text, re.M)
    reds = re.findall(r"^ *--- FAIL: (\S+)", text, re.M)
    reds += re.findall(r"^FAIL\t(\S+ \[.+\])$", text, re.M)
    return (len(green), len(set(reds)), 0, reds) if green or reds else None


def ends(text):
    """Return what each known runner's end in the text says."""
    readers = (mocha, ruby, rspec, phpunit, jest, vitest, pytest, unittest, go)
    return [one for one in (read(text) for read in readers) if one]


def tally(out):
    """Return {"passed", "failed", "skipped", "reds"} of what a command printed, or None when no end of a known runner
    is there. "reds" is None when the names found are not as many as the runner counted."""
    text = COLOUR.sub("", out[-READ:]).replace("\r\n", "\n")
    found = ends(text) or ends(PREFIX.sub("", text))
    if not found:
        return None
    reds, sure = set(), True
    for _, failed, _, names in found:
        names = {" ".join(name.split())[:LONGEST] for name in names}
        sure, reds = sure and len(names) == failed, reds | names
    return {"passed": sum(one[0] for one in found), "failed": sum(one[1] for one in found),
            "skipped": sum(one[2] for one in found), "reds": reds if sure else None}


def told(line, names):
    """Return red names as facts name them, with the command that printed them."""
    return [f"`{line}`: {name}" for name in sorted(names)]


def red_names(run):
    """Return the red tests of a run that names none in a report: as printed, else the command itself."""
    reds = (run.get("tally") or {}).get("reds")
    return told(run["line"], reds) if reds else [f"`{run['line']}`"]


def compared(was, now):
    """Compare one command's runs whose passing tests have no name: (broken names, why it cannot be told, passed).

    "passed": whether a test passed before; what cannot be told is said, never taken for a pass."""
    line, before, after = was["line"], was.get("tally"), now.get("tally")
    passed = was["end"] == "pass" or bool(before and before["passed"])
    if before and after and after["passed"] < before["passed"] and now["end"] == "pass":
        return [f"`{line}`: {after['passed']} tests pass, {before['passed']} did before"], "", True
    if now["end"] == "pass":
        return [], "", True  # all pass now, so each that passed before does
    if was["end"] == "pass":
        return red_names(now), "", True
    blind = f"`{line}` {BLIND}"
    if not before or not after:
        return [], blind, passed
    if before["reds"] is not None and after["reds"] is not None and after["reds"] - before["reds"]:
        return told(line, after["reds"] - before["reds"]), "", passed
    if after["passed"] < before["passed"] or after["failed"] > before["failed"]:
        return [f"`{line}`: {after['passed']} tests pass and {after['failed']} fail; before the change "
                f"{before['passed']} passed and {before['failed']} failed"], "", True
    return [], "" if before["reds"] is not None and after["reds"] is not None else blind, passed
