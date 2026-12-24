"""A Python test that surely only calls a function the change adds, or only checks that it exists."""
import ast
import posixpath
import textwrap

from lean_facts_tree import is_side

CALLS = "it calls the new code and looks at no result"
EXISTS = "it only checks that it exists"
PRESENCE = ("callable", "hasattr")


def source_of(module, test_path, texts):
    """Return the file that is no test which a module name stands for, or None."""
    spelled = module.replace(".", "/")
    beside = posixpath.dirname(test_path)
    if texts(posixpath.join(beside, spelled + ".py")) and is_side(posixpath.join(beside, spelled + ".py")):
        return None  # a helper of the tests lies first on the path
    for path in (spelled + ".py", spelled + "/__init__.py", "src/" + spelled + ".py",
                 "src/" + spelled + "/__init__.py"):
        if texts(path) and not is_side(path):
            return path
    return None


def imported(tree, test_path, texts):
    """Return ({dotted name of a module: its file}, {name imported from a file: (file, its name there)})."""
    modules, names = {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if found := source_of(alias.name, test_path, texts):
                    modules[alias.asname or alias.name] = found
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if inner := source_of(f"{node.module}.{alias.name}", test_path, texts):
                    modules[alias.asname or alias.name] = inner
                elif found := source_of(node.module, test_path, texts):
                    names[alias.asname or alias.name] = (found, alias.name)
    return modules, names


def functions(text):
    """Return the names of a source file's top-level functions."""
    try:
        body = ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError):
        return set()
    return {node.name for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def dotted(node):
    """Return a name or attribute chain as words joined by dots, else ""."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (held := dotted(node.value)):
        return f"{held}.{node.attr}"
    return ""


class Reading:
    """What one test file imports, and which of it the change adds."""

    def __init__(self, path, tree, texts, old_texts):
        self.modules, self.names = imported(tree, path, texts)
        self.texts, self.old_texts = texts, old_texts
        self.local = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef))}

    def added(self, file, name):
        """Say whether the change adds this function to this file."""
        return name in functions(self.texts(file)) - functions(self.old_texts(file))

    def new(self, node):
        """Say whether an expression names a function the change adds, through an import."""
        name = dotted(node)
        if isinstance(node, ast.Name):
            return name in self.names and name not in self.local and self.added(*self.names[name])
        module, _, last = name.rpartition(".")
        return module in self.modules and self.added(self.modules[module], last)

    def calls(self, node):
        """Say whether a node is a call of a new function, with nothing called in its arguments."""
        if not isinstance(node, ast.Call) or not self.new(node.func):
            return False
        given = [*node.args, *(word.value for word in node.keywords)]
        return not any(isinstance(each, (ast.Call, ast.Await, ast.Lambda)) for arg in given for each in ast.walk(arg))

    def present(self, node):
        """Say whether an expression only asks whether a new function is there."""
        if isinstance(node, ast.Compare):
            return (isinstance(node.ops[0], ast.IsNot) and isinstance(node.comparators[0], ast.Constant)
                    and node.comparators[0].value is None and self.new(node.left))
        if not isinstance(node, ast.Call) or getattr(node.func, "id", "") not in PRESENCE or not node.args:
            return False
        if node.func.id == "callable":
            return self.new(node.args[0])
        module, name = dotted(node.args[0]), node.args[1] if len(node.args) == 2 else None
        return (module in self.modules and isinstance(name, ast.Constant)
                and self.added(self.modules[module], name.value))

    def kind(self, node):
        """Return "call", "exists" or "nothing" for a statement that looks at no result; None for any other."""
        if isinstance(node, (ast.Pass, ast.Import, ast.ImportFrom)):
            return "nothing"
        if isinstance(node, ast.Assert):
            return "exists" if self.present(node.test) else None
        if isinstance(node, ast.Assign) and all(isinstance(each, ast.Name) for each in node.targets):
            return "call" if self.calls(node.value) else None
        if not isinstance(node, ast.Expr):
            return None
        value = node.value
        if isinstance(value, ast.Constant):
            return "nothing"
        if self.calls(value):
            return "call"
        asserted = getattr(getattr(value, "func", None), "attr", "")
        if asserted == "assertIsNotNone" and value.args and self.new(value.args[0]):
            return "exists"
        return "exists" if asserted == "assertTrue" and value.args and self.present(value.args[0]) else None


def looks_at_nothing(path, source, body, texts, old_texts):
    """Return CALLS or EXISTS when that is surely all the test does, else "".

    `source`, `body`: the test file's text and the test's own; `texts`, `old_texts`: a file's text now and before.
    """
    try:
        tree, test = ast.parse(source), ast.parse(textwrap.dedent(body)).body[0]
        if test.decorator_list:
            return ""
        reading = Reading(path, tree, texts, old_texts)
        kinds = [reading.kind(node) for node in test.body]
        stored = {node.id for node in ast.walk(test) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        used = {node.id for node in ast.walk(test) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
    except (SyntaxError, ValueError, IndexError, AttributeError, TypeError, RecursionError):
        return ""
    if None in kinds or stored & (used | set(reading.names) | set(reading.modules)):
        return ""
    return CALLS if "call" in kinds else EXISTS if "exists" in kinds else ""
