"""Whether a locked file that is not Python needs a red record: does a test runner collect it as a test?"""
import os
import re

# No test can fail in one of these: data and configuration, by the whole extension.
DATA = ("json", "jsonl", "ndjson", "yaml", "yml", "toml", "ini", "cfg", "conf", "properties", "csv", "tsv", "xml",
        "snap", "txt", "md", "rst", "png", "jpg", "jpeg", "gif", "webp", "ico", "pdf", "bin", "dat", "golden")
DOCTEST = ("txt", "md", "rst")
SCRIPT = ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")
CODE = SCRIPT + ("go", "rb", "java", "kt", "cs", "rs", "swift", "php")
# The path as the runner collects it: it fails a test file with no test, so the name alone asks for the record.
NAMED = re.compile(
    r"(?:[._-](?:test|spec|cy|e2e)\.[cm]?[jt]sx?|(?:^|/)test(?:[-_.][^/]*)?\.[cm]?[jt]sx?|(?:^|/)__tests__/.*"
    r"|(?:^|/)cypress/e2e/.*|_test\.go|(?:_spec|_test)\.rb|(?:^|/)test[^/]*\.rb|(?:Tests?|IT|TestCase)\.(?:java|kt)"
    r"|Tests?\.(?:cs|swift|php))\Z|\.tavern\.ya?ml\Z")
# Runners that collect by what the file says. A hit in a comment only costs a record.
MARKED = {
    "java": r"@\w*Test\b|@(?:TestFactory|TestTemplate|Theory|Property)\b|\bextends\s+\w*TestCase\b",
    "cs": r"\[[^\n]*\b\w*(?:Fact|Theory|Test|TestCase|TestCaseSource|TestMethod)(?:Attribute)?\s*[\](,]",
    "rs": r"#\s*\[[^\]\n]*(?<!cfg\()(?:test|rstest|test_case)\b|\b(?:proptest|quickcheck)!",
    "swift": r"\bfunc\s+test|@Test\b",
}
MARKED["kt"] = MARKED["java"]
# Mocha and node --test collect every script under `test/`: there a file that says it registers a test is one.
REGISTERS = re.compile(r"\b(?:it|test|describe|suite|specify)\s*[(.`]")
# A runner configured to collect other names: what it collects cannot be told from the name.
CONFIGS = re.compile(r"(?:jest|vitest|vite|playwright|cypress)\.config\.\w+|\.mocharc(?:\.\w+)?|package\.json")
PATTERNS = re.compile(r"testMatch|testRegex|testDir|specPattern|\binclude\s*:|\bspec\s*[\"']?\s*:"
                      r"|\b(?:mocha|node --test|ava)\s[^\"&|;\n]*[*/]")


def configured(name, repo):
    """Say whether a runner's configuration in the file's folder, or one above it, names its own test files."""
    folder = os.path.dirname(name)
    while True:
        here = os.path.join(repo, folder)
        for found in os.listdir(here) if os.path.isdir(here) else ():
            if CONFIGS.fullmatch(found):
                with open(os.path.join(here, found), encoding="utf-8", errors="replace") as handle:
                    if PATTERNS.search(handle.read()):
                        return True
        if not folder:
            return False
        folder = os.path.dirname(folder)


def why_collected(name, data, repo=None):
    """Return None when no runner collects the file as a test, else why its red record is asked for."""
    path = name.replace("\\", "/")
    extension = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    if NAMED.search(path):
        return "a test runner collects a file of this name"
    if extension in DATA:
        doctest = extension in DOCTEST and b">>>" in data
        return "cannot tell whether it holds a test: it has `>>>` lines a doctest runs" if doctest else None
    if extension not in CODE:
        return "cannot tell whether it holds a test: this kind of file is not known"
    text = data.decode("utf-8", errors="replace")
    if "\ufffd" in text or "\0" in text:
        return "cannot tell whether it holds a test: not UTF-8 text"
    if extension in MARKED and re.search(MARKED[extension], text):
        return "it holds a test"
    if extension in SCRIPT:
        if re.search(r"(?:^|/)test/", path) and REGISTERS.search(text):
            return "it registers a test, in a folder a runner collects whole"
        if repo and configured(path, repo):
            return "cannot tell whether it holds a test: the runner is configured to collect its own names"
    return None
