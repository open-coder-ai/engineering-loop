"""The tests of a file read line by line: what each one checks, and what keeps it from running."""
import collections
import re

# a check is (how, subject, expected)
Test = collections.namedtuple("Test", "chain checks skips body")
SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
KNOWN = (".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", *SCRIPT)
STRING = r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)"""
COMMENTS = re.compile(rf"({STRING})|//[^\n]*|/\*.*?\*/", re.S)
STARTS = {
    "script": r"""^[ \t]*(?P<mark>[xf])?(?:it|test)(?P<mods>(?:\.\w+)*)\s*(?:\([^()]*\)\s*)?\(\s*(?P<q>['"`])"""
              r"""(?P<name>(?:\\.|(?!(?P=q)).)*)(?P=q)""",
    ".go": r"^func\s+(?P<name>(?:Test|Fuzz|Example)\w*)\s*\(",
    ".rs": r"#\[(?:\w+::)*(?:test|rstest)\b[^\]]*\](?P<mods>[^{;]*?)\bfn\s+(?P<name>\w+)",
    ".java": r"@(?:Test|ParameterizedTest|RepeatedTest)\b(?P<mods>[^{;]*?)\b(?P<name>\w+)\s*\(",
    ".rb": r"""^[ \t]*(?P<mark>x)?(?:(?:it|specify)\s+(?P<q>['"])(?P<name>.*?)(?P=q)|def\s+(?P<def>test_\w+))""",
    ".php": r"function\s+(?P<name>test\w+)\s*\(",
    ".cs": r"\[(?:Fact|Test|Theory|TestMethod)\b(?P<mods>[^{;]*?)\b(?P<name>\w+)\s*\(",
}
STARTS[".kt"] = r"@(?:Test|ParameterizedTest)\b(?P<mods>[^{;=]*?)\bfun\s+(?P<name>`[^`]+`|\w+)\s*\("
ABOVE = re.compile(r"(?:(?:#\[ignore[^\]]*\]|@(?:Disabled|Ignore)\b[^\n]*|\[Ignore[^\]]*\])\s*)+$")
CHECK_LINE = re.compile(r"\b(?:assert\w*!?|expect\w*|should\w*|verify|XCTAssert\w*|panic)\b|\bAssert\.|\brequire\."
                        r"|\bt\.(?:Error|Fatal|Fail)\w*|\.should\b|\$this->assert")
LOCAL = re.compile(r"^(?:(?:const|let|var|val|final)\s+(?:mut\s+)?)?([A-Za-z_]\w*)\s*(?::=|=(?![=>]))\s*(.+)$")
CASE = re.compile(r"^[\[{(].*[\]})],?$")


def _block(source, start):
    """Return where the first block or call that opens at `start` closes."""
    depth, opened = 0, False
    for found in re.finditer(rf"{STRING}|[(){{}}]", source[start:]):
        char = found.group(0)
        if char in ("(", "{"):
            depth, opened = depth + 1, opened or char == "{"
        elif char in (")", "}"):
            depth -= 1
            if depth <= 0 and (opened or char == "}"):
                return start + found.end()
    return len(source)


def _statements(body):
    """Join lines until their round and square brackets close."""
    held, depth = "", 0
    for line in body.splitlines():
        line = line.strip()
        held = f"{held} {line}".strip() if held else line
        bare = re.sub(STRING, "", line)
        depth += sum(bare.count(c) for c in "([") - sum(bare.count(c) for c in ")]")
        if depth <= 0 and held:
            yield held.rstrip(";").strip()
            held, depth = "", 0
    if held:
        yield held


def _lines(body):
    """Return the checks of a test in a language read line by line."""
    env, checks, condition = {}, [], ""
    for line in _statements(body):
        line = re.sub(rf"({STRING})|\b([A-Za-z_]\w*)\b(?!\s*:)",
                      lambda m: m[1] or (env.get(m[2], m[2]) if m.string[m.start() - 1:m.start()] != "." else m[2]),
                      line) if not LOCAL.match(line) else line
        if local := LOCAL.match(line):
            if len(local[2]) < 300:
                env[local[1]] = local[2]
            if not CHECK_LINE.search(local[2]):
                continue
        if re.match(r"(?:\}\s*else\s+)?if\b", line):
            condition = line
        if CHECK_LINE.search(line):
            said = re.sub(r"(\bt\.(?:Error|Fatal)\w*)\(.*\)", r"\1", line)
            if said.startswith("t."):
                said = f"{condition} {said}"
            checks.append(_line_check(said))
        elif CASE.match(line):
            checks.append(("case", line.rstrip(","), ""))
    return checks


def _line_check(line):
    found = re.match(r"(?:await\s+)?expect\((?P<subject>.*)\)\.(?P<matcher>(?:not\.)?\w+)\((?P<value>.*)\)$", line)
    if found:
        return ("expect " + found["matcher"], found["subject"], found["value"])
    return ("line", " ".join(line.split()), "")


def tests_of(path, source):
    """Return {chain: Test} of the text of a file in one of these languages."""
    suffix = "script" if path.endswith(SCRIPT) else path[path.rfind("."):]
    source = source if suffix == ".rb" else COMMENTS.sub(lambda m: m[1] or "", source)
    starts = list(re.finditer(STARTS[suffix], source, re.M))
    off = [(m.start(), _block(source, m.start())) for m in re.finditer(r"\b(?:describe\.skip|xdescribe)\s*\(", source)]
    only = suffix == "script" and re.search(r"\b(?:it|test|describe)\.only\s*\(|^\s*f(?:it|describe)\(", source, re.M)
    found = {}
    for number, start in enumerate(starts):
        groups = start.groupdict()
        name = groups.get("name") or groups.get("def")
        if suffix in (".rb", ".php"):
            end = starts[number + 1].start() if number + 1 < len(starts) else len(source)
        else:
            end = _block(source, start.start() if suffix == "script" else start.end() - 1)
        body = source[start.end():end]
        above = ABOVE.search(source[:start.start()])
        skips = {above[0].strip()} if above else set()
        mods = f"{groups.get('mods') or ''}"
        skips |= {word for word in re.findall(r"skip|todo|skipIf|Disabled|Ignore\b|ignore\b", mods)}
        skips |= {"x"} if groups.get("mark") == "x" else set()
        skips |= {"describe.skip" for begin, stop in off if begin < start.start() < stop}
        skips |= {"only elsewhere"} if only and ".only" not in mods and groups.get("mark") != "f" else set()
        skips |= set(re.findall(r"\bt\.Skip\w*|\bthis\.skip\(|\bmarkTestSkipped|^\s*(?:skip|pending)\b", body, re.M))
        inner = body[body.find("{") + 1:body.rfind("}")] if "{" in body and suffix != ".rb" else body
        if suffix == "script" and "=>" in body and not body[body.find("=>") + 2:].lstrip().startswith("{"):
            inner = body[body.find("=>") + 2:].rstrip(") ;\n")
        key = name if name not in found else f"{name}#{number}"
        found[key] = Test((key,), _lines(inner), skips, " ".join(inner.split()))
    return found
