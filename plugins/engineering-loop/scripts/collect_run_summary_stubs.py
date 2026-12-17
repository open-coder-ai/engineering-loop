"""The stub check of a red record: a skeleton file made to lock a first task holds signatures and nothing else."""
import ast
import os
import re

# what an annotation, a base class or a keyword may be made of: names, dots, subscripts, literals; no call
PLAIN = (ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.Tuple, ast.List, ast.BinOp, ast.BitOr, ast.Load,
         ast.Slice, ast.UnaryOp, ast.USub)


def dotted(node):
    """Return a name or a chain of attributes as text (`abc.abstractmethod`), or '' for any other expression."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = dotted(node.value)
        return f"{head}.{node.attr}" if head else ""
    return ""


def literal(node):
    """Say whether an expression is a literal value (a number, text, None, or a tuple, list, set or dict of them)."""
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False
    return True


def plain(node):
    """Say whether an expression holds only plain parts, so evaluating it runs no code of its own."""
    return node is None or all(isinstance(part, PLAIN) for part in ast.walk(node))


# decorators a skeleton may carry, by what they resolve to; anything else could run code when the file is imported
DECORATORS = {"builtins.property", "builtins.staticmethod", "builtins.classmethod", "dataclasses.dataclass",
              "abc.abstractmethod", "typing.overload", "typing.final", "functools.cache", "functools.lru_cache",
              "functools.wraps"}
ACCESSORS = ("setter", "getter", "deleter")  # `@name.setter` of a property the file defines


def bindings(tree):
    """Return {name the module binds by an import: what it names}, so a decorator's real origin is known."""
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                found[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                found[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return found


def resolved(name, bound):
    """Return the dotted name a decorator's text stands for once its imports are followed, or '' when it is no name."""
    head, _, tail = name.partition(".")
    if head in bound:
        return bound[head] + (f".{tail}" if tail else "")
    return f"builtins.{name}" if name in ("property", "staticmethod", "classmethod") else ""


def decorator_problem(node, bound):
    """Return why a decorator is refused, or '' for a standard one of DECORATORS (a bare name, or a call whose arguments
    are literals or names) and a property's accessor; any other could run code when the file is imported."""
    target = node.func if isinstance(node, ast.Call) else node
    name = dotted(target)
    if isinstance(target, ast.Attribute) and target.attr in ACCESSORS and isinstance(target.value, ast.Name) \
            and not isinstance(node, ast.Call):
        return ""
    plain_call = not isinstance(node, ast.Call) or all(
        literal(part) or dotted(part) for part in [*node.args, *(keyword.value for keyword in node.keywords)])
    if name and resolved(name, bound) in DECORATORS and plain_call:
        return ""
    return f"line {node.lineno} has a decorator that is not a standard one: it could run code when the file is imported"


def signature_problem(node, bound):
    """Return why a function's decorators, defaults or annotations would run code on import, or '' when none would."""
    arguments = node.args
    every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
             *([arguments.vararg] if arguments.vararg else []), *([arguments.kwarg] if arguments.kwarg else [])]
    for decorator in node.decorator_list:
        problem = decorator_problem(decorator, bound)
        if problem:
            return f"function {node.name!r}: {problem}"
    defaults = [*arguments.defaults, *(one for one in arguments.kw_defaults if one is not None)]
    if not all(literal(one) or dotted(one) for one in defaults):
        return f"function {node.name!r} (line {node.lineno}) has a default value that runs code on import"
    if not all(plain(one.annotation) for one in every) or not plain(node.returns):
        return f"function {node.name!r} (line {node.lineno}) has an annotation that runs code on import"
    return ""


def body_problem(node, bound):
    """Return why a function is not a signature with the body `raise NotImplementedError`, or '' when it is."""
    only = node.body[0] if len(node.body) == 1 else None
    if isinstance(only, ast.Raise) and only.cause is None and isinstance(only.exc, ast.Name) \
            and only.exc.id == "NotImplementedError":
        return signature_problem(node, bound)
    return f"function {node.name!r} (line {node.lineno}) has a body other than exactly `raise NotImplementedError`"


def class_problem(node, bound):
    """Return why a class line (its decorators, bases and keywords) would run code on import, or '' when none would."""
    for decorator in node.decorator_list:
        problem = decorator_problem(decorator, bound)
        if problem:
            return f"class {node.name!r}: {problem}"
    if not all(plain(one) for one in [*node.bases, *(keyword.value for keyword in node.keywords)]):
        return f"class {node.name!r} (line {node.lineno}) has a base or keyword that runs code on import"
    return ""


def statement_problem(node, in_class, bound):
    """Return why a statement does not belong in a stub file, or '' when it does."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return ""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return body_problem(node, bound)
    if isinstance(node, ast.ClassDef):
        problem = class_problem(node, bound)
        for inner in node.body:
            problem = problem or statement_problem(inner, True, bound)
        return problem
    if in_class and isinstance(node, ast.AnnAssign) and node.value is None:
        return "" if plain(node.annotation) else f"line {node.lineno} has an annotation that runs code when imported"
    return f"line {node.lineno} is logic ({type(node).__name__}), not a signature"


def defines_signature(tree):
    """Say whether a module defines a function or a method: a file with none is no stub of anything."""
    return any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for node in ast.walk(tree))


def test_file(repo, test):
    """Return the repo-relative path of the Python file a --test names (`file.py::name`, `file.py:name` or the dotted
    `package.module.Class.name`), or '' when no file of the repo is named."""
    text = test.strip()
    candidates = [re.split(r"::|:", text)[0]]
    parts = text.split(".")
    candidates += ["/".join(parts[:count]) + ".py" for count in range(len(parts), 0, -1)]
    root = os.path.realpath(repo)
    for name in candidates:
        path = os.path.realpath(os.path.join(root, name))
        if name.endswith(".py") and path.startswith(root + os.sep) and os.path.isfile(path):
            return os.path.relpath(path, root).replace(os.sep, "/")
    return ""


def add_prefixes(found, name):
    """Add a dotted module name and each package above it: importing `a.b.c` runs a, a.b and a.b.c."""
    parts = name.split(".")
    found.update(".".join(parts[:count]) for count in range(1, len(parts) + 1))


def imported_modules(tree, here):
    """Return the dotted module names a test file imports (`here` is its folder as dotted package parts)."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add_prefixes(found, alias.name)
        elif isinstance(node, ast.ImportFrom):
            keep = len(here) - (node.level - 1)  # a relative import climbs one package for each dot after the first
            prefix = here[:keep] if node.level and keep > 0 else []
            base = ".".join([*prefix, *([node.module] if node.module else [])])
            if base:
                add_prefixes(found, base)
            for alias in node.names:
                add_prefixes(found, f"{base}.{alias.name}" if base else alias.name)
    return found


def module_names(name):
    """Return the dotted names a stub file can be imported by: its path as dots, and without a leading src or lib."""
    parts = name.replace("\\", "/")[:-len(".py")].split("/")
    parts = parts[:-1] if parts[-1] == "__init__" else parts
    names = {".".join(parts)}
    if len(parts) > 1 and parts[0] in ("src", "lib"):
        names.add(".".join(parts[1:]))
    return {one for one in names if one}


def tie_refusal(repo, names, test):
    """Return why a --stub file is not one the locked test imports, or '' when each is: a stub of some other module
    locks nothing about the one the test needs."""
    path = test_file(repo, test)
    if not path:
        return (f"--test {test!r} names no Python file of the repo, so the stub check cannot see which module the test "
                "imports: give the test as file.py::name")
    try:
        with open(os.path.join(repo, path), encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), path)
    except (OSError, SyntaxError, ValueError) as error:
        return f"--test file {path!r} cannot be read as Python: {error}"
    imported = imported_modules(tree, path.split("/")[:-1])
    for name in names:
        if not module_names(name) & imported:
            return f"--stub {name!r} is not a module {path} imports: name the skeleton file the test imports"
    return ""


def stub_refusal(repo, names, test):
    """Return why the named stub files are refused, or '' when each is imported by the locked test and holds only
    signature-only stubs (at least one)."""
    if not names:
        return ("red --output is a NotImplementedError failure: name each skeleton file the tests import with "
                "--stub [file], so its bodies can be checked")
    for name in names:
        path = os.path.join(repo, name)
        if not name.endswith(".py"):
            return f"--stub {name!r}: the stub check reads Python files only"
        try:
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), name)
        except (OSError, SyntaxError, ValueError) as error:
            return f"--stub {name!r} cannot be read as Python: {error}"
        bound = bindings(tree)
        for node in tree.body:
            problem = statement_problem(node, False, bound)
            if problem:
                return f"--stub {name!r} is not a signature-only stub: {problem}"
        if not defines_signature(tree):
            return f"--stub {name!r} defines no function or method: an empty file stubs nothing"
    return tie_refusal(repo, names, test)
