"""A Python test that surely looks at no behaviour: it only calls, finds or re-reads what the change adds."""
import ast
import posixpath
import re
import textwrap

from lean_facts_red import ASSERTS, constant
from lean_facts_tree import is_side

CALLS = "it calls the new code and looks at no result"
EXISTS = "it only checks that it exists"
VALUE = "it only checks a value the change itself writes"
PRESENCE = ("callable", "hasattr")
KINDS = ("list", "dict", "set", "tuple", "str", "int", "float", "bool", "bytes")  # the built-in types a value is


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


def defined(text):
    """Return {name: "function", "constant" (a value written out) or "other"} of a source file's top level."""
    try:
        body = ast.parse(text or "").body
    except (SyntaxError, ValueError, RecursionError):
        return {}
    found = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = "function"
        elif isinstance(node, ast.ClassDef):
            found[node.name] = "other"
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in (each for each in targets if isinstance(each, ast.Name)):
                found[target.id] = "constant" if constant(node.value) else "other"
    return found


def dotted(node):
    """Return a name or attribute chain as words joined by dots, else ""."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (held := dotted(node.value)):
        return f"{held}.{node.attr}"
    return ""


class Reading:
    """What one test file imports, and which of it the change adds."""

    def __init__(self, path, tree, texts, old_texts, values=True):
        self.modules, self.names = imported(tree, path, texts)
        self.texts, self.old_texts, self.values = texts, old_texts, values
        self.looked, self.fixed = [], []  # the new constants an expression looks at, and what it holds them to
        self.local = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef))}

    def added(self, file, name, what=("function",)):
        """Say whether the change adds this name to this file, as one of these kinds."""
        now = defined(self.texts(file))
        return now.get(name) in what and name not in defined(self.old_texts(file))

    def new(self, node, what=("function",)):
        """Say whether an expression names what the change adds, through an import."""
        name = dotted(node)
        if isinstance(node, ast.Name):
            return (name in self.names and name not in self.local
                    and self.added(self.names[name][0], self.names[name][1], what))
        module, _, last = name.rpartition(".")
        return module in self.modules and self.added(self.modules[module], last, what)

    def there(self):
        """Return the kinds of name whose mere presence is new: functions only where nothing is new to re-read."""
        return ("function", "constant", "other") if self.values else ("function",)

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
                    and node.comparators[0].value is None and self.new(node.left, self.there()))
        if not isinstance(node, ast.Call) or getattr(node.func, "id", "") not in PRESENCE or not node.args:
            return False
        if node.func.id == "callable":
            return self.new(node.args[0], self.there())
        module, name = dotted(node.args[0]), node.args[1] if len(node.args) == 2 else None
        return (module in self.modules and isinstance(name, ast.Constant)
                and self.added(self.modules[module], name.value, self.there()))

    def written(self, node):
        """Return how many new constants an expression compares with fixed things; None when it does anything else."""
        if isinstance(node, ast.Constant):
            self.fixed.append(node.value)
            return 0
        if self.values and isinstance(node, (ast.Name, ast.Attribute)) and self.new(node, ("constant",)):
            self.looked.append(dotted(node).rpartition(".")[2])
            return 1
        if isinstance(node, ast.Call):
            named, args = getattr(node.func, "id", ""), node.args
            if node.keywords or not (named == "len" and len(args) == 1 or named == "isinstance" and len(args) == 2
                                     and getattr(args[1], "id", "") in KINDS):
                return None
            return self.written(args[0])
        if not isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict, ast.UnaryOp, ast.BinOp, ast.BoolOp,
                                 ast.Compare, ast.Subscript)):
            return None
        counts = [self.written(each) for each in ast.iter_child_nodes(node) if isinstance(each, ast.expr)]
        return None if None in counts else sum(counts)

    def asserted(self, method, args):
        """Return the kind of a call of unittest's own assertion methods, or None."""
        if not args:
            return None
        if method == "assertIsNotNone" and self.new(args[0], self.there()) or (
                method == "assertTrue" and self.present(args[0])):
            return "exists"
        if method == "assertIsInstance" and len(args) > 1 and getattr(args[1], "id", "") in KINDS:
            args = args[:1]
        counts = [self.written(each) for each in args[:2]]
        if method not in ASSERTS or None in counts:
            return None
        return "value" if sum(counts) else "fixed"

    def kind(self, node):
        """Return "call", "exists", "value", "fixed" or "nothing" for a statement that looks at no behaviour; None for
        any other."""
        if isinstance(node, (ast.Pass, ast.Import, ast.ImportFrom)):
            return "nothing"
        if isinstance(node, ast.Assert):
            if self.present(node.test):
                return "exists"
            count = self.written(node.test)
            return None if count is None else "value" if count else "fixed"
        if isinstance(node, ast.Assign) and all(isinstance(each, ast.Name) for each in node.targets):
            return "call" if self.calls(node.value) else None
        if not isinstance(node, ast.Expr):
            return None
        value = node.value
        if isinstance(value, ast.Constant):
            return "nothing"
        if self.calls(value):
            return "call"
        return self.asserted(getattr(getattr(value, "func", None), "attr", ""), getattr(value, "args", []))


def asked_for(request, names, values):
    """Say whether the request itself names each value looked at: the name, and what it is held to."""
    def said(words):
        return re.search(rf"(?i)(?<![A-Za-z0-9]){words}(?![A-Za-z0-9])", request)

    held = [value for value in values if not isinstance(value, bool) and value is not None]
    return bool(names) and all(said("[ _-]?".join(map(re.escape, name.split("_")))) for name in names) and all(
        said(re.escape(str(value))) for value in held)


def looks_at_nothing(path, source, body, texts, old_texts, values=True, request=""):
    """Return CALLS, VALUE or EXISTS when that is surely all the test does, else "".

    `source`, `body`: the test file's text and the test's own; `texts`, `old_texts`: a file's text now and before;
    `values`: the change brings the code, so a constant it adds is its own writing.
    """
    try:
        tree, test = ast.parse(source), ast.parse(textwrap.dedent(body)).body[0]
        if test.decorator_list:
            return ""
        reading = Reading(path, tree, texts, old_texts, values)
        kinds = [reading.kind(node) for node in test.body]
        stored = {node.id for node in ast.walk(test) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        used = {node.id for node in ast.walk(test) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
    except (SyntaxError, ValueError, IndexError, AttributeError, TypeError, RecursionError):
        return ""
    if None in kinds or stored & (used | set(reading.names) | set(reading.modules)):
        return ""
    looked = "value" in kinds or "exists" in kinds
    if "call" in kinds:
        return "" if "fixed" in kinds and not looked else CALLS
    if "value" in kinds:
        return "" if asked_for(request, reading.looked, reading.fixed) else VALUE
    return EXISTS if "exists" in kinds else ""
