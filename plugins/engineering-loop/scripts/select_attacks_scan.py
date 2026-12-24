"""Match the cards to a plan or to the lines a diff adds: bounded, in a fixed order, keeping only names and numbers."""
import functools
import re

from check_sizing import changed_files, parse_block, sizing_line, task_id
from select_checks_areas import matches
from select_checks_diff import diff_text, header_path, lines_of, unseen_lines
from select_checks_read import read_text

# a diff is outside text: at most this much of it is matched, so it can never slow the answer down
MAX_LINE = 1000
MAX_FILE_LINES = 3000
MAX_LINES = 12000
MAX_NAME = 120
HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)")
COMMENT = re.compile(r"\s*(?:#(?:\s|$)|//|/\*|\*(?:\s|$))")
UNSAFE_NAME = re.compile(r"[^\w./@+\[\]-]")
# words are not looked for in prose or in tests: a card there asks about code that does not run for a user
DOCS = ("*.md", "*.rst", "*.adoc", "docs/*", "README*", "CHANGELOG*", "LICENSE*")
TESTS = ("tests/*", "test/*", "__tests__/*", "spec/*", "testdata/*", "fixtures/*", "evals/*", "*.md.*",
         "test_*.py", "*_test.py",
         "*_test.go", "*.test.ts", "*.test.tsx", "*.test.js", "*.test.jsx", "*.spec.ts", "*.spec.js", "*Test.java",
         "*Tests.java", "*Test.cs", "*Tests.cs", "*_spec.rb", "*_test.rb", "*Test.php", "conftest.py")


# a data file holds names and prose, not calls: only a card whose paths name the file reads its lines
DATA_FILES = ("*.json", "*.jsonl", "*.csv", "*.tsv", "*.lock")
DOCSTRING = ('"""', "'''")
# a version number or a digest: a line that differs from a removed one only in these is a bump, not a new line
VERSION = re.compile(r"\d+(?:\.\d+)+|\b[0-9a-f]{32,}\b")


def clean(name):
    """Return a file name as it may be printed: no spaces or marks a sentence could be made of, and cut."""
    return UNSAFE_NAME.sub("?", name)[:MAX_NAME]


@functools.lru_cache(maxsize=4096)
def skipped(path):
    """Say whether words are not looked for in this file."""
    return matches(path, DOCS) or matches(path, TESTS)


def hit(hits, card, signal, name, line, order=-1):
    """Record that one signal of a card matched; the first one in reading order (a name before any line) picked it."""
    found = hits.setdefault(card.id, {"by": (clean(name), line), "order": order, "signals": set()})
    if order < found["order"]:
        found.update(by=(clean(name), line), order=order)
    found["signals"].add(signal)


def required(tokens):
    """Return strings of which every match of the parsed tokens holds at least one, the longest set, or None."""
    found, run = [], ""
    for op, value in [*tokens, (None, None)]:
        if str(op) == "LITERAL":
            run += chr(value)
            continue
        found.append([run.lower()])
        run = ""
        if str(op) == "SUBPATTERN":
            found.append(required(value[3]))
        elif str(op) == "BRANCH":
            each = [required(branch) for branch in value[1]]
            found.append([word for words in each for word in words] if all(each) else None)
        elif str(op) in ("MAX_REPEAT", "MIN_REPEAT") and value[0]:
            found.append(required(value[2]))
    usable = [words for words in found if words and min(map(len, words)) > 1]
    return max(usable, key=lambda words: min(map(len, words)), default=None)


@functools.cache
def literals(source):
    """Return the strings one of which a line must hold to match the pattern, or None: a cheap test before the search.

    Read from the standard library's own parse of the pattern; where that is not there, every line is searched.
    """
    parser = getattr(re, "_parser", None)
    return required(parser.parse(source)) if parser else None


def match_paths(cards, files, hits):
    """Record each card whose path patterns name one of the files."""
    for card in cards:
        for pattern in card.paths:
            found = next((path for path in files if re.search(pattern, path)), None)
            if found:
                hit(hits, card, "path " + pattern, found, 0)


def still(output):
    """Return the files of a diff whose changed lines differ only in version numbers, or that it deletes."""
    name, header, gone, come, quiet = None, False, {}, {}, set()
    for line in lines_of(output):
        line = line.removesuffix("\r")
        if line.startswith("diff --git "):
            name, header = None, True
        elif header and line.startswith(("--- ", "+++ ")):
            found = header_path(line[4:], "a/" if line[0] == "-" else "b/")
            if line[0] == "+" and found is None:
                quiet.add(name)
            name = found or name
        elif line.startswith("@@"):
            header = False
        elif not header and name and line.startswith(("+", "-")):
            side = come if line[0] == "+" else gone
            side.setdefault(name, []).append(VERSION.sub("0", line[1:].rstrip()))
    return quiet | {name for name in come if sorted(come[name]) == sorted(gone.get(name, []))}


def data_name(path):
    """Return the path when it is a data file, else None."""
    return path if matches(path, DATA_FILES) else None


def reads(card, data):
    """Say whether a card looks for its words here: in a data file only when its paths name that file."""
    return data is None or any(re.search(pattern, data) for pattern in card.paths)


def match_lines(cards, rows, hits):
    """Record each card a word of which matches one of the (name, number, text) rows."""
    first = {}
    for name, number, text in rows:
        first.setdefault((text[:MAX_LINE], data_name(name)), (name, number))
    lines = [(text, text.lower(), data, where) for (text, data), where in first.items()]
    everything = "\n".join(low for _, low, _, _ in lines)
    for card in cards:
        for pattern in card.words:
            needed = literals(pattern.pattern)
            if needed and not any(word in everything for word in needed):
                continue
            for order, (text, low, data, where) in enumerate(lines):
                if (not needed or any(word in low for word in needed)) and reads(card, data) and pattern.search(text):
                    hit(hits, card, pattern.pattern, *where, order)
                    break


def added_rows(output, repo, files, unread):
    """Yield (path, line number, text) for every line the diff adds, then of each file it shows no text for.

    An added line that is a removed one of the same file with other version numbers is left out.
    """
    new, seen, header, number, gone = None, set(), False, 0, set()
    for line in lines_of(output):
        line = line.removesuffix("\r")
        if line.startswith("diff --git "):
            new, header, gone = None, True, set()
        elif header and line.startswith("+++ "):
            new = header_path(line[4:], "b/")
            seen.add(new)
        elif header and line.startswith("--- "):
            seen.add(header_path(line[4:], "a/"))
        elif found := HUNK.match(line):
            header, number = False, int(found.group(1))
        elif not header and line.startswith("-"):
            if VERSION.search(line):
                gone.add(VERSION.sub("0", line[1:]))
        elif not header and line.startswith("+"):
            if new and (not gone or VERSION.sub("0", line[1:]) not in gone):
                yield new, number, line[1:]
            number += 1
    for name in files:
        if name not in seen and not skipped(name):
            for count, (_, _, text) in enumerate(unseen_lines(repo, name, unread), 1):
                yield name, count, text


def bounded(rows, notes):
    """Yield the code rows within the limits; say once that something was left unread."""
    total, per_file, cut = 0, {}, False
    for name, number, text in rows:
        if skipped(name) or COMMENT.match(text) or text.lstrip().startswith(DOCSTRING):
            continue
        per_file[name] = per_file.get(name, 0) + 1
        if per_file[name] > MAX_FILE_LINES:
            cut = True
            continue
        total += 1
        if total > MAX_LINES:
            cut = True
            break
        yield name, number, text
    if cut:
        notes.append(f"attack cards: not every added line was read (limits: {MAX_FILE_LINES} a file, {MAX_LINES})")


def of_diff(args, cards):
    """Return (hits, notes) for the diff base..head, or base to the working tree."""
    hits, notes, unread = {}, [], []
    files = changed_files(args.repo, args.base, args.head)
    output = diff_text(args.repo, args.base, args.head, unread)
    quiet = still(output)
    match_paths(cards, [name for name in files if name not in quiet], hits)
    match_lines(cards, bounded(added_rows(output, args.repo, files, unread), notes), hits)
    if unread:
        notes.append("attack cards: part of the diff was not read")
    return hits, notes


def task_rows(text, task):
    """Return (line number, text) of the task's section, or of the whole text without a task."""
    inside, rows = task is None, []
    for number, line in enumerate(text.splitlines(), 1):
        if task and re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            inside = task_id(line) == task.upper()
        if inside:
            rows.append((number, line))
    return rows


def of_plan(args, cards):
    """Return (hits, notes) for a plan's task: its declared files by name, its own lines by word."""
    text = read_text(args.plan, explicit=True)
    hits = {}
    if args.task:
        match_paths(cards, parse_block(sizing_line(text, args.task))["files"], hits)
    name = args.plan.replace("\\", "/").rsplit("/", 1)[-1]
    rows = [(name, number, line) for number, line in task_rows(text, args.task)][:MAX_FILE_LINES]
    match_lines(cards, rows, hits)
    return hits, []
