"""A test's name: read from a list, matched to what a runner prints, and looked for in a file no runner names."""
import os
import re

ABSENT, UNCHANGED = "there is no such test in the tree", "the test is not new or changed"
WRAPPED = re.compile(r"""^(['"`])([^'"`]+)\1$""")  # a title may be written in quotes
COMMA = re.compile(r",(?![^\[]*\])")  # a comma inside [parameters] is part of the name
STARTS = re.compile(r"[\s`]*(?:[^,:]*\.\w+|[^\s,:]+/[^\s,:]+)::")  # `file.ext::` or `folder/file::`
PLAIN = (".py", ".rs")  # their tests are named by a word: a comma after one starts the next name
WORDS = (".py", ".rs", ".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx", ".mts", ".cts")
BESIDE = (*WORDS, ".rb", ".php")  # their results name the test's own file
UNITTEST = re.compile(r"^(\w+) \(((?:\w+\.)*\w+)\)$")  # `test_a (tests.test_m.Case.test_a)`
DOTTED = re.compile(r"^((?:\w+\.)+\w+)(\[.*\])?$", re.DOTALL)  # `Case.test_a[1.5]`
FILLED = re.compile(r"%[sdifjo]|\$\{[^{}]*\}|\$[A-Za-z_][\w.]*|#\{[^{}]*\}")  # what a title takes from a row of cases


def parts(name):
    """Return (file, chain) of a test named as file::name."""
    file, chain, _ = read_name(name)
    return file, chain


def read_name(name):
    """Return (file, chain, whole) of a test's name; `whole`: its module is written, so no group is left out."""
    file, _, rest = name.partition("::")
    file = file.removeprefix("./")
    chain = [WRAPPED.sub(r"\2", part) for part in rest.split("::")] if rest else []
    if file.endswith(".py") and len(chain) == 1:
        return (file, *dotted(file, chain[0]))
    return file, chain, False


def dotted(file, said):
    """Return (chain, whole) of a Python test written with dots, as unittest and pytest print one."""
    if printed_as := UNITTEST.match(said):
        method, where = printed_as.groups()  # before 3.11 the method is not repeated in the brackets
        said = where if where.split(".")[-1] == method else f"{where}.{method}"
    if not (found := DOTTED.match(said)):
        return [said], False  # a dot inside [parameters] alone is part of them
    words, module = found[1].split("."), file.removesuffix(".py").split("/")
    cut = next((n for n in range(min(len(module), len(words) - 1), 0, -1) if words[:n] == module[-n:]), 0)
    return [*words[cut:-1], words[-1] + (found[2] or "")], cut > 0


def split(value):
    """Return the test names of a comma-separated list; a title's own commas stay in it."""
    found = []
    for piece in COMMA.split(value):
        before = parts(found[-1])[0].strip(" `") if found and "::" in found[-1] else ""
        if before and not before.endswith(PLAIN) and not STARTS.match(piece):
            found[-1] += "," + piece
        else:
            found.append(piece)
    names = (one.strip().rstrip(" ,") for one in found)
    return [name for name in (one.strip("` ") if one.startswith("`") else one for one in names) if name]


def plain(words):
    """Return the words of a chain of names as one line, whatever stands between two of them."""
    return " ".join(re.sub(r"::| [>›] |(?<=\w)#(?=\w)", " ", " ".join(words)).replace("()", "").split())


def ran_as(result, file):
    """Return the names a runner gave a test, as the points write them."""
    path = result["path"]
    if file.endswith(".py"):  # unittest names a class inside a class with a dot
        path = [part for one in path for part in one.split(".")]
    ran = [*path, result["name"]]
    return [part for one in ran for part in one.split("/")] if file.endswith(".go") else ran


def matches(name, result):
    """Say whether a runner's result is the test a point names: by its title, alone or after its groups' titles."""
    file, chain, whole = read_name(name)
    if not chain:
        return False
    where = result["file"]
    if where.endswith(BESIDE):
        same = where == file or where.endswith("/" + file) or file.endswith("/" + where)
    else:  # go names the package folder, cargo's unit tests nothing
        same = not where or where == file or os.path.dirname(file) == where
    if not same:
        return False
    ran = ran_as(result, file)
    if file.endswith((".py", ".php")) and "[" not in chain[-1]:
        ran = [*ran[:-1], re.sub(r"\[.*\]$", "", ran[-1])]
    wanted = [piece.replace(" ", "_") for part in chain for piece in part.split("/")] if file.endswith(".go") else chain
    return any(plain(ran[at:]) == plain(wanted) for at in range(1 if whole else len(ran)))


def several(name, results):
    """Say whether a name written with dots fits more than one test; the rows of one test are one."""
    written = name.partition("::")[2]
    if "::" in written or parts(name)[1] == [WRAPPED.sub(r"\2", written)]:
        return False
    return len({(one["file"], *one["path"], re.sub(r"\[.*", "", one["name"])) for one in results}) > 1


def fits(name, result):
    """Say whether a result is one of the cases of a title that is filled in for each row, as `joins %s` is."""
    file, chain = parts(name)
    if not chain or not FILLED.search(chain[-1]):
        return False
    title = ".+".join(map(re.escape, FILLED.split(chain[-1])))
    return bool(re.fullmatch(title, result["name"], re.DOTALL)) and matches(
        "::".join([file, *chain[:-1], result["name"]]), result)


# the opening of a test, or of a function, in the languages whose runners are read by their exit code alone
OPENING = re.compile(
    r"""(?:(?<![\w.])(?:it|test|specify|scenario|example|should|describe|context|subtest|def)(?:\.\w+)*\s*\(?\s*"""
    r"""(['"`])((?:\\.|(?!\1)[^\\\n])*)\1"""
    r"""|(?<![\w.])(?:def|func|fun|function|fn|void|sub|proc|Task)\s+(?:self\.)?(?:`([^`]+)`|(\w+)))""")
# where each test has an opening of the above: elsewhere a title only has to stand in the file
KNOWN = (*BESIDE, ".java", ".kt", ".cs", ".go", ".swift", ".ex", ".exs", ".sh", ".bash", ".bats")
# in a shell `test` compares two texts
SHELL = re.compile(r"""@test\s+(['"])((?:\\.|(?!\1)[^\\\n])*)\1|^\s*(?:function\s+(\w+)|(\w+)\s*\(\))""")
MARKS = ("//", "/*", "*", "--", "<!--")  # what opens a comment line; "#" does too, but not as Rust's "#["
BLOCK = re.compile(r"(?m)^[^\S\n]*/\*")  # where a block comment opens at the start of a line
SKIPPED = re.compile(r"(?<![\w.])(?:x(?:it|test|describe|context|specify|example)|"
                     r"(?:it|test|describe|context|suite|specify)\.(?:skip|todo))\b\s*[(\s]")
TAIL = re.compile(r"\s*(?:@.*|#\[.*|\[\w.*\]|[\]})>;,]*|end\b.*)$")  # what stands between two tests and is neither's
MARKED = re.compile(r"@(?:\w+\.)*(?:Test|ParameterizedTest)\b|\[(?:Fact|Theory|Test|TestMethod|TestCase)\b")
BROUGHT = re.compile(r"\s*(?:import|from|use|using|require|require_relative|require_once|include|package|namespace)\b"
                     r"|.*\brequire\(")


def nothing(line):
    """Say whether a line of a test file is empty or a comment, by how it begins."""
    text = line.lstrip()
    return not text or text.startswith(MARKS) or text.startswith("#") and not text.startswith("#[")


def lines_of(source):
    """Return the lines of a file that are no comment."""
    kept, at = [], 0
    for found in BLOCK.finditer(source):  # one pass: an opening with no end is looked for once, not from every line
        if found.start() < at:
            continue
        end = source.find("*/", found.end())
        if end < 0:
            break
        kept.append(source[at:found.start()])
        at = end + 2
    return [line for line in ("".join(kept) + source[at:]).splitlines() if not nothing(line)]


def blocks(file, source):
    """Return [(title, a function or not, its text)] of a file; what stands before the first has the title "", and so
    has a test that is set to be skipped."""
    found, opening = [("", True, [])], SHELL if file.endswith((".sh", ".bash", ".bats")) else OPENING
    for line in lines_of(source):
        if SKIPPED.search(line):
            found.append(("", False, []))
        elif opened := opening.search(line):
            quoted = opened.group(2)
            title = re.sub(r"\\(.)", r"\1", quoted) if quoted is not None else opened.group(3) or opened.group(4)
            found.append((title, quoted is None, []))
        if not BROUGHT.match(line):
            found[-1][2].append(line.strip())
    for _, _, lines in found:
        while lines and TAIL.match(lines[-1]):
            lines.pop()
    return [(title, function, "\n".join(lines)) for title, function, lines in found]


def last(file, chain):
    """Return the test's own title: Class#method names the method, and a method's brackets are not part of it."""
    title = chain[-1].rsplit(" > ", 1)[-1]
    return title if file.endswith(WORDS) else re.sub(r"\(\)$", "", re.sub(r"^[\w:]+(?:#(?=\w)|\.(?=\w+$))", "", title))


def is_titled(title, wanted):
    """Say whether a title in the file is the wanted one: the same words, or filled in for one row of cases."""
    if title == wanted or plain([title]) == plain([wanted]):
        return True
    pattern = ".+".join(map(re.escape, FILLED.split(title)))
    return bool(FILLED.search(title)) and re.sub(r"[.+*?\\\s]", "", pattern) != "" and bool(
        re.fullmatch(pattern, wanted, re.DOTALL))


def standing(file, source, wanted, titled):
    """Return the lines, no comments, a title stands in: quoted, or as a word where no test has a known opening."""
    said = re.escape(wanted)
    there = re.compile(rf"""(['"`]){said}\1""" + ("" if titled and file.endswith(KNOWN) else rf"|(?<!\w){said}(?!\w)"))
    return [line.strip() for line in lines_of(source) if not SKIPPED.search(line) and there.search(line)]


def absent(file, source, old, chain):
    """Return why a file does not hold the named test as a new or changed one, or ""."""
    wanted, now, was = last(file, chain), blocks(file, source), blocks(file, old or "")
    if len(now) == 1 and wanted == os.path.basename(file).split(".")[0]:
        return ""  # a plain script, which is one test and named as such
    mine = [text for title, _, text in now if title and (is_titled(title, wanted) or wanted.endswith(" " + title))]
    mine = mine or standing(file, source, wanted, len(now) > 1)
    if not mine:
        return ABSENT
    kept = {text for _, _, text in was} | {line.strip() for line in (old or "").splitlines()}
    if any(text not in kept for text in mine):
        return ""
    shared = {text for title, function, text in was if function and "test" not in title.lower()}
    moved = any(function and "test" not in title.lower() and text not in shared for title, function, text in now)
    return "" if moved else UNCHANGED  # a table or a helper the test reads may have changed


def written(file, source, chain):
    """Say whether a test of this very title stands in the file, not one that is filled in for each row of cases."""
    return any(plain([title]) == plain([last(file, chain)]) for title, _, _ in blocks(file, source))


def others(file, source, title):
    """Return the titles of the file's other tests."""
    marked = bool(MARKED.search(source))  # any function may be a test then, whatever its name
    return {one for one, function, _ in blocks(file, source) if one and one != title
            and (marked or not function or "test" in one.lower())}


def printed(out, title):
    """Say whether a runner's output has a line of its own for a test of exactly this title."""
    for line in out.splitlines():
        said = re.sub(r"^\s*(?:\d+\)|(?:not )?ok \d+|[^\w\s])?\s*(?:\w+#(?=\w))?", "", line)
        said = re.sub(r"\s*(?:\((?:\d+ ?ms|FAILED - \d+)\)|\[[^\]]*\]:?|:)?\s*$", "", said)
        if plain([said]) == plain([title]):
            return True
    return False
