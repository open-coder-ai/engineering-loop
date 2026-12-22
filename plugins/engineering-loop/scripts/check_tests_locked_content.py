"""Which locked test-folder files need a red record: those that hold a test, and those where that cannot be told."""
import ast
import re

# No test can fail in one of these: data and configuration, by the whole extension.
DATA = ("json", "jsonl", "ndjson", "yaml", "yml", "toml", "ini", "cfg", "conf", "properties", "csv", "tsv", "xml",
        "snap", "txt", "md", "rst", "png", "jpg", "jpeg", "gif", "webp", "ico", "pdf", "bin", "dat", "golden")
DOCTEST = ("txt", "md", "rst")

HELPER_STATEMENTS = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef,
                     ast.ClassDef)


def is_helper_file(data):
    """Say whether a test file's bytes hold no test: Python that parses, whose only top-level statements are imports,
    assignments, defs, classes and a docstring, and in which no function or assigned name starts with "test"."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError):
        return False
    for statement in tree.body:
        docstring = isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
        if not (docstring or isinstance(statement, HELPER_STATEMENTS)):
            return False
    for node in ast.walk(tree):
        names = [node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) \
            else []
        for target in targets:
            names += target_names(target, adds_test(node, tree) if node in tree.body else None)
        if any(name.lower().startswith("test") for name in names):
            return False
    return True


def adds_test(node, tree):
    """Return a function that says whether an attribute target of this top-level assignment adds a test: the class is
    a TestCase, or the value is a function or lambda. `Cfg.test_mode = True` on a plain class sets data."""
    functions = {each.name for each in tree.body if isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef))}
    cases = {each.name for each in tree.body if isinstance(each, ast.ClassDef) and any(
        (getattr(base, "id", None) or getattr(base, "attr", "")).endswith("TestCase") for base in each.bases)}
    value = getattr(node, "value", None)
    callable_value = isinstance(value, ast.Lambda) or (isinstance(value, ast.Name) and value.id in functions)

    def counts(target):
        return callable_value or (isinstance(target.value, ast.Name) and target.value.id in cases)
    return counts


def target_names(target, attributes):
    """Return the names an assignment target binds. `attributes` is None inside a function (an attribute there is
    data: `self.test_dir = ...`), else adds_test's answer for an attribute target."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Attribute):
        return [target.attr] if attributes and attributes(target) else []
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in target_names(each, attributes)]
    if isinstance(target, ast.Starred):
        return target_names(target.value, attributes)
    return []


# Comments and strings of each language, read left to right so a quote in a comment opens nothing.
C_LIKE = r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'"
TOKENS = {
    "js": re.compile(C_LIKE + r"|`(?:\\.|[^`\\])*`"
                     r"|(?:(?<=[(,=:\[!&|?{};])|(?<=return)|^)[ \t]*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|"
                     r"[^/\\\n\[])+/", re.S | re.M),
    "go": re.compile(C_LIKE + r"|`[^`]*`", re.S),
    "c": re.compile(r'@?"""(?:.*?)"""|@"(?:""|[^"])*"|' + C_LIKE, re.S),
    "rust": re.compile(r"//[^\n]*|/\*.*?\*/|r(#*)\".*?\"\1|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\\n])'", re.S),
    "ruby": re.compile(r"^=begin.*?^=end|#[^\n{]*$|\"(?:\\.|#(?!\{)|[^\"\\\n#])*\"|'(?:\\.|[^'\\\n])*'", re.S | re.M),
}

# What a file that registers or declares a test says, per language, comments and strings left out.
JS_TEST = re.compile(
    r"(?<![\w$.])(?:(?:it|describe|suite|specify|xit|xtest|xdescribe|fit|fdescribe|QUnit)(?![\w$])(?!\s*:)"
    r"|test(?![\w$])(?!\s*:)|(?:bench|context)\s*[(`.]|(?:t|tap|Deno)\s*\.\s*test\b)|globalThis\s*[\[.]|\\u")
JS_TEST_MODULE = re.compile(r"""['"](?:node:test|vitest|@jest/globals|@playwright/test|mocha|bun:test|tap|ava)['"]""")
JS_CALL = re.compile(r"\s*(?:await\s+)?(?!(?:if|for|while|switch|catch|function|return)\b)"
                     r"(?:[A-Za-z_$][\w$.]*\s*\(|\()")
PATTERNS = {
    "go": re.compile(r"^\s*func\s*(?:\([^)]*\)\s*)?(?:Test|Benchmark|Fuzz|Example)(?![a-z])|\bvar\s+_\s*="
                     r"|\b(?:Describe|Context|DescribeTable|It|Specify|Entry)\s*\(", re.M),
    "java": re.compile(r"@(?:[\w.]*Test|TestFactory|TestTemplate|Theory|Property|Example|RunWith|Suite|Nested)\b"
                       r"|\b(?:extends|implements)\b|\bvoid\s+test\w*\s*\("),
    "cs": re.compile(r"[\[,]\s*[\w.]*(?:Fact|Theory|Test|TestCase|TestCaseSource|TestMethod|TestClass"
                     r"|TestFixture)(?:Attribute)?\s*[\](,]|\bclass\s+\w+(?:<[^>]*>)?\s*:"),
    "rust": re.compile(r"#\s*\[(?!\s*cfg\b)[^\]]*(?:test|case)|^\s*(?:[\w:]+::)?(?!macro_rules\b)\w+!\s*[({\[]", re.M),
    "ruby": re.compile(r"(?<![\w:])(?:RSpec\.(?!configure\b)\w+|describe|context|it|specify|example|feature|scenario"
                       r"|shared_examples\w*|shared_context|test)\b(?!\s*[=:.,)\]])|\bdef\s+test_|<\s*[\w:]*"
                       r"(?:Test|TestCase|Spec)\b"),
}
LANGUAGE = {"js": "js", "jsx": "js", "ts": "js", "tsx": "js", "mjs": "js", "cjs": "js", "mts": "js", "cts": "js",
            "go": "go", "java": "java", "cs": "cs", "rs": "rust", "rb": "ruby"}
# A file named as a test is one, whatever it holds: the runner collects it and fails it when it is empty.
TEST_NAMED = {"js": re.compile(r"[._-](?:test|spec|cy|e2e)\.\w+\Z"),
              "java": re.compile(r"(?:Tests?|IT|TestCase)\.java\Z"), "cs": re.compile(r"Tests?\.cs\Z"),
              "ruby": re.compile(r"(?:_spec|_test)\.rb\Z|(?:^|/)test_[^/]*\.rb\Z")}


def stripped(language, text):
    """Return the text with comments and strings blanked, so a word in one is not read as code."""
    family = language if language in ("js", "go", "rust", "ruby") else "c"
    def blank(found):
        token = found.group(0)
        if token.startswith("`") and "${" in token and family == "js":
            return token  # a template that runs code is read as code
        return " " + "\n" * token.count("\n")
    return TOKENS[family].sub(blank, text)


def why_red(name, data):
    """Return None when the file is known to hold no test, else why its red record is asked for."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    extension = base.rsplit(".", 1)[-1].lower() if "." in base else ""
    if extension == "py":
        return None if is_helper_file(data) else "it holds a test, or more than definitions"
    if base.lower().endswith((".tavern.yaml", ".tavern.yml")):
        return "it holds a test"
    language = LANGUAGE.get(extension)
    if not language and extension not in DATA:
        return "cannot tell whether it holds a test: this kind of file is not read"
    if not language and extension not in DOCTEST:
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None if not language else "cannot tell whether it holds a test: not UTF-8 text"
    if not language:
        return "cannot tell whether it holds a test: it has `>>>` lines a doctest runs" if ">>>" in text else None
    if language in TEST_NAMED and TEST_NAMED[language].search(name):
        return "it is named as a test file"
    if language == "go" and not name.endswith("_test.go") and not PATTERNS["go"].search(stripped("go", text)):
        return None
    if language in ("java", "cs") and "\\u" in text:
        return "cannot tell whether it holds a test: it has unicode escapes"
    code = stripped(language, text)
    if language != "js":
        return "it holds a test, or may inherit or generate one" if PATTERNS[language].search(code) else None
    if JS_TEST.search(code) or JS_TEST_MODULE.search(text):
        return "it holds a test, or uses a test function's name"
    if any(JS_CALL.match(part) for part in top_level(code)):
        return "cannot tell whether it holds a test: it calls a function as it loads"
    return None


def top_level(code):
    """Return the statements of JavaScript text outside every bracket, each cut at its first one."""
    parts, current, depth = [], "", 0
    for char in code:
        if depth == 0:
            if char in ";\n":
                parts.append(current)
                current = ""
                continue
            current += char
        if char in "({[":
            depth += 1
        elif char in ")}]":
            depth = max(depth - 1, 0)
            if depth == 0 and char == "}":
                parts.append(current)
                current = ""
    parts.append(current)
    return parts
