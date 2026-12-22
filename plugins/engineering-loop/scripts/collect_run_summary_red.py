"""The red line of `record red`: one runner line that shows the named test failing, not the code failing to load."""
import re

FILE_EXTENSIONS = ("py", "js", "ts", "tsx", "jsx", "rs", "go", "rb", "java", "kt", "php", "cs", "c", "cc", "cpp", "mjs")

# An error that means no test ran, or the code under it did not load or build.
SETUP_ERROR = re.compile(
    r"(?<![A-Za-z0-9_])(?:ImportError|ModuleNotFoundError|SyntaxError|IndentationError|NameError|LoadError"
    r"|ClassNotFoundException|NoClassDefFoundError)(?![A-Za-z0-9_])"
    r"|(?i:collected 0 items|no tests ran|\bRan 0 tests|cannot find module|cannot find package|cannot find symbol"
    r"|cannot load such file|could not compile|compilation (?:error|failed)|unresolved compilation"
    r"|\berror\[E\d+\]|\berror (?:TS|CS)\d+|command not found|no such file or directory|\bENOENT\b"
    r"|\bundefined: |build failed|setup failed|syntax error:|test suite failed to run|ERR_MODULE_NOT_FOUND"
    r"|MODULE_NOT_FOUND|failed to (?:resolve import|load url|import test module)|error collecting)")

# An error a test raised, or an assertion it made: what comes after it on the line is its message.
TEST_ERROR = re.compile(
    r"(?<![\w.])(?:[a-z]\w*\.)*[A-Z]\w*(?:Error|Exception)(?=\s*(?:[:(\[]|$)|\s+at\s)"
    r"|AssertionError|AssertionFailedError|ComparisonFailure|DID NOT RAISE|\bFailed:|\bassert\b|\bassertion\b"
    r"|\b[Ee]xpected\b|\bexpect\(|\bAssert\.\w+|\bgot\b|\bwant\b|\bpanicked at\b|^\s*[✕✗✘×]")

# No proof whatever error the line starts with: a test that never ran its assertion.
NO_PROOF = re.compile(r"fixture '[^']*' not found|missing \d+ required positional argument")
# A test that was skipped or expected to fail did not fail.
SKIPPED = re.compile(r"^\s*(?:XFAIL|XPASS|SKIP(?:PED)?\b|--- SKIP|[○↓]\s)"
                     r"|\.\.\.\s*(?:skipped|expected failure|ignored)\b")
# A line of source, not of a runner.
SOURCE = re.compile(r"^\s*(?:(?:async\s+)?def|func|fn|function|public|private)\s|^\s*(?:it|test|describe)\s*\(")

# Where a line says which test it is: never read as the error.
LOCATION = re.compile(r"\S+::\S+|[\w./\\-]+\.(?:%s)\b[\w./:\\-]*|\((?:\w+\.){2,}\w+\)" % "|".join(FILE_EXTENSIONS))

ZERO_FAILURES = re.compile(r"\b0\s+(?:failed|failures?|errors?)\b|\b(?:failures?|errors?|failed)\s*[=:]\s*0\b"
                           r"|\bno\s+(?:failures?|errors?)\b|\bpassed\b(?!.*\b(?:failed|error))", re.IGNORECASE)
FAILURE_TOKEN = re.compile(r"(?-i:\b(?:FAIL(?:ED|URE)?|Fail(?:ed|ure)|failed|failure)\b)|\bERROR\b"
                           r"|AssertionError|\b[1-9]\d*\s+(?:failed|failures?|errors?)\b"
                           r"|\b(?:failures?|errors?|failed)\s*[=:]\s*[1-9]|\b\w*Error\b|\bpanic\b|Traceback"
                           r"|\bexpected\b|\bassert", re.IGNORECASE)
FAILURE_LINE = re.compile(r"error|fail|assert|exception|traceback|panic|expected", re.IGNORECASE)

# A line the runner writes only for a failing test: Jest, Vitest, Mocha, RSpec.
FAILED_MARK = re.compile(r"^\s*(?:[✕✗✘×●]\s|\d+\)\s|rspec \S+:\d+ # )")
PASSED_MARK = re.compile(r"^\s*[✓✔√]")

TEST_FILE = re.compile(r"^\S+?\.(?:%s)(?:::|:| > | › |\s+)" % "|".join(FILE_EXTENSIONS))


def test_name(test):
    """Return the part of --test after its last '::', ':', '.' or space, with a trailing [parameters] dropped."""
    text = re.sub(r"\[[^\]]*\]$", "", test.strip())
    return re.split(r"::|[:. ]", text)[-1]


def real_failure(output):
    """Return whether a red line reports a failure, not a pass or a zero failure count."""
    stripped = ZERO_FAILURES.sub(" ", output)
    return bool(FAILURE_TOKEN.search(stripped))


def word(text, output):
    """Return whether the output holds the text as a whole word."""
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(text)}(?![A-Za-z0-9_])", output)


def setup_failure(output, title):
    """Say whether the line's raised error is a setup failure: the first error it names, the test's own name and
    location left out, is an import, syntax, collection or build error."""
    if "_FailedTest" in output:
        return True
    text = output
    if re.search(r"Error|Exception|assert|expected", title) and not re.fullmatch(r"\w*(?:Error|Exception)", title):
        text = text.replace(title, " ")
    text = LOCATION.sub(" ", text)
    setup, raised = SETUP_ERROR.search(text), TEST_ERROR.search(text)
    return bool(setup) and (raised is None or setup.start() <= raised.start())


def names_test(test, output):
    """Return why the line does not name the test, or ''."""
    name = test_name(test)
    whole = re.sub(r"\[[^\]]*\]$", "", test.strip())
    if not name or not word(name, output):
        return f"red --output does not name the test {name!r} (--test after its last '::', ':', '.' or space)"
    if not re.fullmatch(r"[a-z]+", name) or name == whole or word(whole, output):
        return ""
    title = TEST_FILE.sub("", whole).strip()
    parts = re.split(r"[.#]", whole)
    if len(parts) > 1 and parts[-2][:1].isupper() and word(f"{parts[-2]}.{name}", output):
        return ""  # a dotted id, named by its class (`SlugTest.words`)
    stem = re.split(r"[/\\]", whole.split("::")[0])[-1].rsplit(".", 1)[0]
    if title != whole and title != name and word(title, output):
        return ""
    # a one-word test: a runner's failed-test line, or the name after its file's (`SlugTest.words`)
    if title == name and (FAILED_MARK.match(output) or word(f"{stem}.{name}", output)
                          or word(f"{stem} > {name}", output)):
        return ""
    return f"red --output names only {name!r}, a plain word; it must carry the whole test name {whole!r}"


def red_refusal(test, output):
    """Return why a red --output is refused, or '' when it is one line that shows the named test failing."""
    if test_name(test) in FILE_EXTENSIONS:
        return f"--test {test!r} names a file, not a test: give the test's own name"
    shows = FAILED_MARK.match(output) or (FAILURE_LINE.search(output) and real_failure(output))
    ran = not (PASSED_MARK.match(output) or SKIPPED.search(output) or SOURCE.match(output))
    if "\n" in output.strip() or not ran or not shows:
        return "red --output is the runner's one failing line for the test (it names an error, failure or assertion)"
    title = TEST_FILE.sub("", re.sub(r"\[[^\]]*\]$", "", test.strip())).strip()
    if NO_PROOF.search(output) or setup_failure(output, title):
        return "red --output shows a setup failure (import, syntax or name error, no test run), not the test failing"
    return names_test(test, output)
