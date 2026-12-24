"""Read points.md and shown.md strictly, and say which sentence of the request stands in no point."""
import os
import re
import lean_limits
from loop_md import read_text, write_atomic

TOUCHES = ("public", "data", "security", "package")
MARKER = "[hidden text removed]"  # what scrub_content.py leaves where it took hidden text out of an issue
SHARE = 0.6  # of a sentence's words, in the points drawn from it
STOP = frozenset((
    "a an the and or but of to in on at for with by from as is are be been being was were it its this that these those "
    "i we you they he she me us our your their my so if then than there here also too just please kindly can could "
    "would should will shall may might must need needs want wants like make makes do does done get gets let lets "
    "have has had when where which who what how into over about some any all each every very really now new way "
    "able sure use uses using add adds").split())
FILLER = frozenset(
    "thanks thank thankyou cheers regards best hi hello hey dear morning afternoon evening much advance good great "
    "awesome nice help appreciate appreciated team all everyone folks lot many again day look take let know "
    "question questions below following".split())
NEGATIONS = frozenset("not no never without none nothing cannot don't doesn't won't can't shouldn't mustn't".split())
ABBREVIATION = re.compile(r"\b(e\.g|i\.e|etc|vs|cf)\.", re.IGNORECASE)
ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)]|[a-z]\))\s+(?:\[[ xX]\]\s+)?")
SPLIT = re.compile(r"(?<=[.!?;])\s+|(?<=[。！？；])|\s*,?\s+\band[, ]+also\b\s*", re.IGNORECASE)
POINT = re.compile(r"^P(\d+):\s*(.*?)\s*$")
BACKGROUND = re.compile(r"^Background:\s*(.*?)\s*$")  # a sentence of the request that asks for nothing
WISHFUL = re.compile(r"(?i)\b(?:must|should|shall|add|make|please|fix|remove|change|need(?:s)? to|has to|have to"
                     r"|don't|do not|never|always|ensure|want|would like)\b")


def named_files(text):
    """Return the files the points name as the run's own, from every `Files:` line; the guard reads them so too."""
    said = re.findall(r"(?mi)^Files:(.*)$", text)
    found = (name.strip(" `[]").replace("\\", "/") for line in said for name in line.split(","))
    return {name[2:] if name.startswith("./") else name for name in found} - {""}


def shown_files(text):
    """Return the files shown.md names: its `Also:` lines, and the files of the tests under its points."""
    found = set()
    for line in (line.strip() for line in text.lstrip("\ufeff").splitlines()):
        if line.lower().startswith("also:"):
            found.update(listed(line[5:]))
        elif re.match(r"P\d+:", line) and not re.match(r"P\d+:\s*(not done|no test)", line):
            for part in line.split(":", 1)[1].split(";"):
                part = re.sub(r"^\s*(changes|removes):", "", part)
                found.update(name.split("::")[0] for name in split_tests(part) if "::" in name)
    return {name.replace("\\", "/").removeprefix("./") for name in found} - {""}


class Wrong(Exception):
    """A file the lead or the builder wrote does not read as it must."""


def words(text):
    """Return the lower-case words of a text, plurals and verb endings cut."""
    found = []
    for word in re.findall(r"[\w']+", text.lower().replace("’", "'")):
        word = word.strip("'")
        for end in ("ing", "ed", "es", "s"):
            if len(word) - len(end) >= 3 and word.endswith(end) and not word.endswith("ss"):
                word = word[:-len(end)]
                if end in ("ing", "ed") and word[-1] == word[-2] and word[-1] in "bdgmnprt":
                    word = word[:-1]  # logged -> log
                break
        if len(word) > 3 and word.endswith("e"):
            word = word[:-1]
        if word:
            found.append(word)
    return found


STOPPED = frozenset(words(" ".join(STOP)))
FILLED = frozenset(words(" ".join(FILLER)))
DENIED = frozenset(words(" ".join(NEGATIONS)))


def content(text):
    """Return the words of a text that carry what it asks."""
    return {word for word in words(text) if word not in STOPPED and word not in DENIED}


def blocks(request):
    """Yield each paragraph and list item of a request; code blocks, headings and rules are left out."""
    held, fenced = [], False
    for line in [*request.replace(MARKER, " ").splitlines(), ""]:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            line = ""
        elif fenced:
            continue
        bare = line.strip()
        item = ITEM.match(line)
        skip = not bare or bare.startswith("#") or re.fullmatch(r"-{3,}|\*{3,}|Issue #\d+", bare)
        if (skip or item) and held:
            yield " ".join(held)
            held = []
        if not skip:
            held.append(line[item.end():].strip() if item else bare)


def demands(request):
    """Return the sentences and demands of a request that a point must hold."""
    found = []
    for block in blocks(request):
        block = ABBREVIATION.sub(lambda match: match.group(1).replace(".", "") + " ", block)
        parts = re.split(SPLIT, block)
        for index, part in enumerate(parts):
            part = part.strip()
            asks = content(part)
            intro = part.endswith(":") and len(asks) <= 3 and index == len(parts) - 1
            if asks - FILLED and not intro and not lean_limits.only_a_limit(part):
                found.append(part)
    return found


def held(demand, points):
    """Say whether a demand stands in the points that were drawn from it."""
    asks = content(demand)
    covering, denied = set(), False
    for point in points:
        said = content(point)
        shared = asks & said
        if shared and (len(shared) * 2 >= len(said) or len(shared) >= SHARE * len(asks)):
            covering |= said
            denied = denied or bool(DENIED & set(words(point)))
    numbers = {word for word in asks if word.isdigit()}
    if DENIED & set(words(demand)) and not denied:
        return False
    return numbers <= covering and len(asks & covering) >= SHARE * len(asks)


def within(part, whole):
    """Say whether the words of one text stand in another, in order and unbroken."""
    part, whole = words(part), words(whole)
    return bool(part) and any(whole[at:at + len(part)] == part for at in range(len(whole) - len(part) + 1))


def missing(request, points, background=()):
    """Return the demands of the request that stand in no point and were not named as background."""
    texts = [point["text"] for point in points]
    return [demand for demand in demands(request)
            if not held(demand, texts) and not any(within(demand, one) for one in background)]


def wishful(background):
    """Return the background sentences that hold a plain demand word."""
    return [one for one in background if WISHFUL.search(one)]


def unasked(path, background):
    """Return the background sentences that read like a wish and were not asked about yet; keep in path that they
    were."""
    before = read_text(path).split("\n") if os.path.isfile(path) else []
    asks = [one for one in wishful(background) if one not in before]
    if asks:
        write_atomic(path, "\n".join([*before, *asks]))
    return asks


def listed(value):
    """Return the names of a comma-separated line."""
    return [name.strip().strip("`") for name in value.split(",") if name.strip().strip("`")]


def tail(lines, label, after):
    """Return the index of the last line that starts with a label, past `after`."""
    for index in range(len(lines) - 1, after, -1):
        if lines[index].startswith(label):
            return index
    raise Wrong(f"no `{label}` line in its place")


def parse_points(text, request=""):
    """Return {request, points, files, touches, limits, assumed} of points.md; `request` stands for an empty Request
    part, and `Limits:`, between `Touches:` and `Assumed:`, may be left out for none."""
    lines = [line.rstrip() for line in text.lstrip("﻿").strip().splitlines()]
    if not lines or lines[0] != "Request:":
        raise Wrong("the first line must be `Request:`, alone")
    files_at = tail(lines, "Files:", 0)
    touches_at = tail(lines, "Touches:", files_at)
    assumed_at = tail(lines, "Assumed:", touches_at)
    limits_at = next((at for at in range(touches_at + 1, assumed_at) if lines[at].startswith("Limits:")), assumed_at)
    limits = lean_limits.parse(lines[limits_at][7:]) if limits_at < assumed_at else []
    if limits is None:
        raise Wrong(f"`Limits:` is `none` or any of: {', '.join(lean_limits.NAMES)}")
    end = files_at
    while end > 0 and (BACKGROUND.match(lines[end - 1]) or not lines[end - 1]):
        end -= 1
    background = [found.group(1) for found in map(BACKGROUND.match, lines[end:files_at]) if found and found.group(1)]
    at = end - 1
    while at > 0 and (POINT.match(lines[at]) or not lines[at]):
        at -= 1
    points = [POINT.match(line) for line in lines[at + 1:end] if line]
    if not points:
        raise Wrong("no `P1:` line right before `Files:` (one line a point)")
    for number, found in enumerate(points, 1):
        if int(found.group(1)) != number or not found.group(2):
            raise Wrong(f"point {number} must read `P{number}: <the sentence>`")
        if lean_limits.only_a_limit(found.group(2)):
            raise Wrong(f"P{number} is a limit, not a point: put it on the `Limits:` line and number the rest")
    said = "\n".join(lines[1:at + 1]).strip()
    if not said and not request:
        raise Wrong("nothing stands under `Request:`")
    if said and request and words(said) != words(request):
        raise Wrong("the words under `Request:` are not the issue's: leave them out, the program has them")
    files = listed(lines[files_at][6:])
    touched = [name.lower() for name in listed(" ".join(lines[touches_at:limits_at])[8:])]
    if not files:
        raise Wrong("`Files:` names no file")
    if not touched or (touched != ["none"] and set(touched) - set(TOUCHES)):
        raise Wrong(f"`Touches:` is `none` or any of: {', '.join(TOUCHES)}")
    assumed = "\n".join([lines[assumed_at][8:], *lines[assumed_at + 1:]]).strip()
    if not assumed:
        raise Wrong("`Assumed:` is each own choice, or `none`")
    if unsaid := [one for one in background if not within(one, request or said)]:
        raise Wrong(f"`Background:` is a sentence of the request, word for word; not so: {unsaid[0][:120]}")
    return {"request": request or said, "files": files, "touches": [] if touched == ["none"] else touched,
            "background": background, "limits": limits,
            "points": [{"id": f"P{found.group(1)}", "text": found.group(2)} for found in points],
            "assumed": [] if assumed.lower() == "none" else [line for line in assumed.splitlines() if line.strip()]}


def split_tests(value):
    """Return the test names of a line, a comma inside brackets being part of a name."""
    return [name.strip().strip("`") for name in re.split(r",(?![^\[]*\])", value) if name.strip()]


def shown_tests(name, value):
    """Return the tests of a point, and the old tests it says it changes or removes."""
    wrong = Wrong(f"{name} must be `file::test, file::test`, `not done: why` or `no test: why`; after tests only "
                  "`; changes: file::test` and `; removes: file::test`")
    first, *more = [part.strip() for part in value.split(";")]
    found = {"tests": split_tests(first)}
    for part in more:
        label, colon, names = part.partition(":")
        if not colon or label not in ("changes", "removes") or label in found:
            raise wrong
        found[label] = split_tests(names)
    if not all(tests and all("::" in test for test in tests) for tests in found.values()):
        raise wrong
    return found


def parse_shown(text, points):
    """Return {id: {tests, changes, removes} | {not_done} | {no_test}} of shown.md: a line a point, no other."""
    found = {}
    ids = [point["id"] for point in points]
    for line in (line.strip() for line in text.lstrip("﻿").splitlines()):
        if not line or line.lower().startswith("also:") and listed(line[5:]):
            continue
        match = re.match(r"^(P\d+):\s*(.+)$", line)
        if not match or match.group(1) not in ids or match.group(1) in found:
            raise Wrong(f"`{line[:60]}` is not one line for one point")
        name, value = match.groups()
        why = re.match(r"^(not done|no test):\s*(.*)$", value)
        if why and why.group(2):
            found[name] = {"not_done" if why.group(1) == "not done" else "no_test": why.group(2)}
        else:
            found[name] = shown_tests(name, value)
    lacking = [name for name in ids if name not in found]
    if lacking:
        raise Wrong(f"no line for {', '.join(lacking)}")
    return found
