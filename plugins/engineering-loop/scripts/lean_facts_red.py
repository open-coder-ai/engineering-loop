"""Tell a red run at the base that misses the change's behaviour from a broken setup, and read one test's text."""
import ast
import posixpath
import re
import textwrap

# A name or a module the run says is not there: missing behaviour only when the change adds it.
NAMES = (r"cannot import name '(\w+)'", r"does not provide an export named '(\w+)'", r"\bundefined: (?:\w+\.)?(\w+)",
         r"\.(\w+) undefined \(", r"cannot find (?:function|value|type|struct|trait|macro)[^`]*`(?:\w+::)*(\w+)`",
         r"no `(\w+)` in", r"no (?:method|function or associated item|field|variant)[^`]*`(\w+)`",
         r"unresolved imports? `(?:\w+::)*(\w+)`", r"has no exported member '(\w+)'")
MODULES = (r"No module named '([\w.]+)'", r"Cannot find (?:module|package) '([^']+)'",
           r"cannot load such file -- (\S+)", r"Failed opening required '([^']+)'")
QUOTED = re.compile(r"""(['"`])(?:\\.|(?!\1)[^\\])*\1""")
SOURCE = re.compile(r"\.(?:[cm]?[jt]sx?|rb|php)$")
DEFINES = re.compile(r"\b(?:def|class|module|function|const)\s+(?:self\.)?(\w+)")
FILES = (r"FileNotFoundError[^\n]*?'([^'\n]+)'", r"ENOENT[^\n]*?'([^'\n]+)'", r"open ([^\s:]+): no such file")
SETUP = (r"fixture '\w+' not found", r"PermissionError|EACCES", r"ConnectionRefusedError|ECONNREFUSED",
         r"command not found|executable file not found", r"can't find crate|no matching package named",
         r"no required module provides package|cannot find package", r"MemoryError|OSError: \[Errno 28\]")
# words, in small letters, of code that makes a file
WRITERS = {"open", "write", "writefile", "writefilesync", "createwritestream", "dump", "save", "create", "touch",
           "copy", "copyfile", "rename", "writetext", "writestring", "writealltext"}
READ = 20_000  # of one failure's text: its end, so hostile output takes little time
WORD = re.compile(r"[A-Za-z_]\w*")
MODULE = re.compile(r"""^\s*from\s+([\w.]+)|(['"][^'"]+['"])|^\s*import\s+([\w., ]+)""")  # what an import names


def stem(path):
    """Return a path's file name without its extensions."""
    return posixpath.basename(path.replace("\\", "/")).split(".")[0]


def module_added(module, added):
    """Say whether the change adds the module a runner could not find."""
    module = module.replace("\\", "/")  # Node names a missing file by its whole Windows path
    if module.startswith((".", "/")) or module[1:3] == ":/":
        return any(stem(path) in (stem(module), posixpath.basename(module)) for path in added)
    spelled = module.replace(".", "/")
    return any(f"/{path}".find(f"/{spelled}/") >= 0 or f"/{path}".endswith(f"/{spelled}.py") for path in added)


# the operating system's errors a change may handle: what a run prints, and the names a handler gives them
HANDLED = ((r"PermissionError|EACCES|EPERM", {"PermissionError", "EACCES", "EPERM"}),
           (r"ConnectionRefusedError|ECONNREFUSED", {"ConnectionRefusedError", "ConnectionError", "ECONNREFUSED"}),
           (r"Errno 28|ENOSPC", {"ENOSPC"}),
           (r"FileNotFoundError|ENOENT|no such file", {"FileNotFoundError", "ENOENT"}))
FRAME = re.compile(r'''File "([^"]+)", line|^([^\s:][^:\n]*\.py):\d+:|\((?:file://)?(/[^\s():]+):\d+:\d+\)''', re.M)


def handles(err, names, changed):
    """Say whether the change handles the system error a failure shows: it names it, or its own code raised it."""
    held = next((known for pattern, known in HANDLED if re.search(pattern, err)), None)
    if held is None:
        return False
    if names & (held | {"OSError"}):
        return True
    frames = [next(filter(None, found)).replace("\\", "/") for found in FRAME.findall(err)]
    at = frames[0 if frames and frames[0].endswith((".js", ".ts", ".mjs", ".cjs")) else -1] if frames else ""
    return any(at == path or at.endswith("/" + path) for path in changed)


def written(name, names):
    """Say whether the change's own code makes a file of this name: it holds the name's words, or it writes files and
    holds the ending. The file is new then, so it can't be there without the change."""
    said = {word.lower() for word in names}
    words, ending = re.findall(r"[a-z]+", stem(name).lower()), posixpath.splitext(name)[1][1:].lower()
    parts = {part for word in said for part in word.split("_")} | said
    return bool(words) and set(words) <= parts or ending in said and bool(WRITERS & parts)


def judge(err, names, added, changed=()):
    """Return (missing behaviour or not, why, the missing names) for one failure's text at the base.

    `names`: the words of the lines the change adds outside its tests; `added`, `changed`: the files it adds
    and the ones it alters that are no test's.
    """
    missing, err = [], err[-READ:]
    for pattern in MODULES:
        for module in re.findall(pattern, err):
            if not module_added(module, added):
                return False, f"broken setup: the module or package {module} is not there", []
            missing.append(re.split(r"[./\\]", SOURCE.sub("", module.rstrip("/\\")))[-1])
    for pattern in NAMES:
        for name in re.findall(pattern, err):
            if name in names:
                missing.append(name)
            elif not missing:
                return False, f"broken setup: {name} is not there, and the change does not add it", []
    if handles(err, names, changed):
        return True, "", missing
    for pattern in FILES:
        for path in re.findall(pattern, err):
            name = posixpath.basename(path.replace("\\", "/"))
            if name not in {posixpath.basename(one) for one in added} and not written(name, names):
                return False, f"broken setup: the file {posixpath.basename(path)} is not there", []
    for pattern in SETUP:
        if found := re.search(pattern, err):
            return False, f"broken setup: {found.group(0)}", []
    return True, "", missing


def python_text(source, chain):
    """Return the source of a def named by its classes and name, decorators included, or None."""
    try:
        body = ast.parse(source).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    found = None
    for part in chain:
        found = next((node for node in body if getattr(node, "name", None) == part), None)
        if found is None:
            break
        body = found.body
    if found is None and len(chain) == 1:
        found = next((node for node in ast.walk(ast.parse(source)) if getattr(node, "name", None) == chain[0]), None)
    if found is None:
        return None
    first = min([found.lineno, *(mark.lineno for mark in getattr(found, "decorator_list", []))])
    return "\n".join(source.splitlines()[first - 1:found.end_lineno])


STARTS = re.compile(r"^\s*(?:(?:export\s+)?(?:it|test|describe)(?:\.\w+)*\s*\(|func\s|(?:pub\s+)?(?:async\s+)?fn\s|"
                    r"(?:it|test|specify|describe|context)\s+['\"]|def\s|public\s+(?:static\s+)?function\s|"
                    r"#\[(?:\w+::)*test)")


def text_of(path, source, chain):
    """Return the text of the test a chain of names points at, or None when it is not found."""
    name = re.sub(r"\[.*\]$", "", chain[-1])
    if path.endswith(".py"):
        return python_text(source, [*chain[:-1], name])
    lines = source.splitlines()
    opening = re.compile(rf"""(?:['"`]{re.escape(name)}['"`]|\b(?:func(?:tion)?|fn|def)\s+{re.escape(name)}(?!\w))""")
    for start, line in enumerate(lines):
        if opening.search(line):
            end = next((at for at in range(start + 1, len(lines)) if STARTS.match(lines[at])), len(lines))
            return "\n".join(lines[start:end])
    return None


def defined(missing, added, read):
    """Return what the added ruby and php files of these names define: their users load a file and name none of it."""
    return [name for path in added if path.endswith((".rb", ".php")) and stem(path) in missing
            for name in DEFINES.findall(read(path))]


def imported_from(source, missing):
    """Return the names a test file takes from a missing module, the module's own among them; a name that is missing
    from a module that is there takes no other with it."""
    found = set(missing)
    for line in source.splitlines():
        module = MODULE.search(line) if re.match(r"\s*(from|import|const|let|var)\b", line) else None
        if module and set(missing) & set(WORD.findall(next(filter(None, module.groups())))):
            found.update(WORD.findall(line))
    return found - {"from", "import", "const", "let", "var", "require", "as"}


def uses(body, source, missing):
    """Say whether a test's own text names something that was missing when its file did not load."""
    first, *rest = body.splitlines() or [""]
    opened = re.split(r"=>|\{|\bdo\b", QUOTED.sub("", first[:READ]), maxsplit=1)[1:]  # its title and name are no use
    return bool(imported_from(source, missing) & set(WORD.findall("\n".join([*opened, *rest]))))


# unittest's own comparisons: any other call may hide a check, so a test that has one is not spoken of
ASSERTS = {"assertEqual", "assertNotEqual", "assertTrue", "assertFalse", "assertIs", "assertIsNot", "assertIsNone",
           "assertIsNotNone", "assertIn", "assertNotIn", "assertIsInstance", "assertNotIsInstance", "assertGreater",
           "assertGreaterEqual", "assertLess", "assertLessEqual", "assertAlmostEqual", "assertCountEqual",
           "assertListEqual", "assertDictEqual", "assertSetEqual", "assertTupleEqual", "assertMultiLineEqual",
           "assertSequenceEqual"}
HEADER = re.compile(r"""^[^\n]*?\b(?:it|test)(?:\.\w+)*\s*(?:\([^()]*\)\s*)?\(\s*(['"`])(?:\\.|(?!\1)[^\\\n])*\1"""
                    r"""\s*,\s*(?:\{[^{}]*\}\s*,\s*)?(?:async\s+)?"""
                    r"""(?:function\b[^(]*\([^()]*\)|\([^()]*\)\s*=>|\w+\s*=>)""")
TRIVIAL = re.compile(r"(?:expect\(\s*true\s*\)\.to\w+\(\s*true\s*\)|assert(?:\.ok|!)?\(\s*true\s*\))")
CHECKS = re.compile(r"[\w!\]]\s*\(|\b(?:assert|should|expect|throw|panic)\b")


def constant(node):
    """Say whether an asserted expression surely compares only fixed things: no name, attribute or call in it."""
    fixed = (ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.UnaryOp, ast.BinOp, ast.BoolOp, ast.Compare,
             ast.unaryop, ast.operator, ast.boolop, ast.cmpop, ast.expr_context)
    return all(isinstance(each, fixed) for each in ast.walk(node))


def empty_statement(node):
    """Say whether a test's statement asserts nothing about a result and can hide no assertion."""
    if isinstance(node, (ast.Pass, ast.Import, ast.ImportFrom)):
        return True
    if isinstance(node, ast.Assert):
        return constant(node.test)
    if not isinstance(node, ast.Expr):
        return False
    value = node.value
    if isinstance(value, (ast.Constant, ast.Name, ast.Attribute)):
        return True
    if not isinstance(value, ast.Call) or getattr(value.func, "attr", "") not in ASSERTS or not value.args:
        return False
    return all(map(constant, value.args[:2]))


SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def inside_of(path, body):
    """Return what a test of this language does, past its opening; None when the opening cannot be read."""
    if path.endswith((".go", ".rs")):
        return body.partition("{")[2] if "{" in body else None
    found = HEADER.match(body) if path.endswith(SCRIPT) else None
    return body[found.end():] if found else None


def checks_little(path, body):
    """Say whether a test surely asserts nothing about a result.

    Anything that could hide a check (a name that is compared, any call, a loop, a `with`) makes this False.
    """
    if path.endswith(".py"):
        try:
            found = ast.parse(textwrap.dedent(body)).body[0]
            return all(map(empty_statement, found.body))
        except (SyntaxError, ValueError, IndexError, AttributeError, RecursionError):
            return False
    inside = inside_of(path, body)
    return inside is not None and not CHECKS.search(TRIVIAL.sub("", inside))


def without_imports(source, missing):
    """Return a Python test file with the missing names taken out of its imports, or None when none was there."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    lines, changed = source.splitlines(), False
    for node in sorted((n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))),
                       key=lambda n: -n.lineno):
        module = set((getattr(node, "module", None) or "").split("."))
        kept = [] if module & set(missing) else [
            alias for alias in node.names if not set(alias.name.split(".")) & set(missing)]
        if len(kept) == len(node.names):
            continue
        said = "pass"
        if kept:
            node.names = kept
            said = ast.unparse(node)
        first = lines[node.lineno - 1]
        indent = first[:len(first) - len(first.lstrip())]
        lines[node.lineno - 1:node.end_lineno] = [indent + said] + [""] * (node.end_lineno - node.lineno)
        changed = True
    return "\n".join(lines) + "\n" if changed else None
