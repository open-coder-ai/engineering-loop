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
MODULES = (r"No module named '([\w.]+)'", r"Cannot find (?:module|package) '([^']+)'")
FILES = (r"FileNotFoundError[^\n]*?'([^'\n]+)'", r"ENOENT[^\n]*?'([^'\n]+)'", r"open ([^\s:]+): no such file")
SETUP = (r"fixture '\w+' not found", r"PermissionError|EACCES", r"ConnectionRefusedError|ECONNREFUSED",
         r"command not found|executable file not found", r"can't find crate|no matching package named",
         r"no required module provides package|cannot find package", r"MemoryError|OSError: \[Errno 28\]")
READ = 20_000  # of one failure's text: its end, so hostile output takes little time
WORD = re.compile(r"[A-Za-z_]\w*")


def stem(path):
    """Return a path's file name without its extensions."""
    return posixpath.basename(path).split(".")[0]


def module_added(module, added):
    """Say whether the change adds the module a runner could not find."""
    if module.startswith((".", "/")):
        return any(stem(path) in (stem(module), posixpath.basename(module)) for path in added)
    spelled = module.replace(".", "/")
    return any(f"/{path}".find(f"/{spelled}/") >= 0 or f"/{path}".endswith(f"/{spelled}.py") for path in added)


def judge(err, names, added):
    """Return (missing behaviour or not, why, the missing names) for one failure's text at the base.

    `names`: the words of the lines the change adds outside its tests; `added`: the files it adds.
    """
    missing, err = [], err[-READ:]
    for pattern in MODULES:
        for module in re.findall(pattern, err):
            if not module_added(module, added):
                return False, f"broken setup: the module or package {module} is not there", []
            missing.append(re.split(r"[./]", module.rstrip("/"))[-1])
    for pattern in NAMES:
        for name in re.findall(pattern, err):
            if name in names:
                missing.append(name)
            elif not missing:
                return False, f"broken setup: {name} is not there, and the change does not add it", []
    for pattern in FILES:
        for path in re.findall(pattern, err):
            if posixpath.basename(path.replace("\\", "/")) not in {posixpath.basename(one) for one in added}:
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
                    r"#\[(?:\w+::)*test)")


def text_of(path, source, chain):
    """Return the text of the test a chain of names points at, or None when it is not found."""
    name = re.sub(r"\[.*\]$", "", chain[-1])
    if path.endswith(".py"):
        return python_text(source, [*chain[:-1], name])
    lines = source.splitlines()
    opening = re.compile(rf"""(?:['"`]{re.escape(name)}['"`]|\b(?:func|fn)\s+{re.escape(name)}\b)""")
    for start, line in enumerate(lines):
        if opening.search(line):
            end = next((at for at in range(start + 1, len(lines)) if STARTS.match(lines[at])), len(lines))
            return "\n".join(lines[start:end])
    return None


def imported_from(source, missing):
    """Return the names a test file takes from a missing module, the module's own among them."""
    found = set(missing)
    for line in source.splitlines():
        if re.match(r"\s*(from|import|const|let|var)\b", line) and found & set(WORD.findall(line)):
            found.update(WORD.findall(line))
    return found - {"from", "import", "const", "let", "var", "require", "as"}


def uses(body, source, missing):
    """Say whether a test's own text names something that was missing when its file did not load."""
    wanted = imported_from(source, missing)
    return bool(wanted & set(WORD.findall("\n".join(body.splitlines()[1:]))))


PRESENCE = ("callable", "hasattr")
ASSERTS = re.compile(r"^(?:assert(?!Raises|Warns|Logs|NoLogs|_)\w*|fail)$")  # those others call what they get


def constant(node):
    """Say whether an asserted expression can tell nothing of a result: a constant, or that something exists."""
    if isinstance(node, (ast.Constant, ast.Name, ast.Attribute)):
        return True
    if isinstance(node, ast.Compare):
        nothing = isinstance(node.comparators[0], ast.Constant) and node.comparators[0].value is None
        return all(isinstance(each, ast.Constant) for each in [node.left, *node.comparators]) or (
            nothing and isinstance(node.ops[0], ast.IsNot) and isinstance(node.left, (ast.Name, ast.Attribute)))
    return isinstance(node, ast.Call) and getattr(node.func, "id", "") in PRESENCE


def empty_statement(node, names, assigned):
    """Say whether a test's statement asserts nothing about a result and can hide no assertion."""
    if isinstance(node, (ast.Pass, ast.Import, ast.ImportFrom)):
        return True
    if isinstance(node, ast.Assert):
        return constant(node.test) and not set(n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)) & assigned
    if not isinstance(node, (ast.Expr, ast.Assign)):
        return False
    value = node.value
    if isinstance(value, (ast.Constant, ast.Name, ast.Attribute)):
        return True
    if not isinstance(value, ast.Call):
        return False
    called = getattr(value.func, "attr", getattr(value.func, "id", ""))
    if ASSERTS.match(called):
        used = {n.id for arg in value.args for n in ast.walk(arg) if isinstance(n, ast.Name)}
        return not used & assigned and all(map(constant, value.args[:2]))
    return called in names  # the new thing called, and what it gives dropped or only kept


def checks_little(path, body, names):
    """Say whether a test surely asserts nothing about a result; `names`: the words the change adds.

    Anything that could hide a check (a helper, a loop, a `with`) makes this False: never a guess.
    """
    if path.endswith(".py"):
        try:
            found = ast.parse(textwrap.dedent(body)).body[0]
            assigned = {n.id for n in ast.walk(found) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            return all(empty_statement(node, names, assigned) for node in found.body)
        except (SyntaxError, ValueError, IndexError, AttributeError, RecursionError):
            return False
    inside = body.split("\n", 1)[1] if "\n" in body else body.partition("{")[2]
    inside = re.sub(r"(?:expect\(\s*true\s*\)\.to\w+\(\s*true\s*\)|assert(?:\.ok|!)?\(\s*true\s*\))", "", inside)
    return not re.search(r"[\w!\]]\s*\(|\bassert\b|\bthrow\b|\bpanic\b", inside)
