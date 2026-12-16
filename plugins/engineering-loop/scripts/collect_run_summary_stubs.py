"""The stub check of a red record: a skeleton file made to lock a first task holds signatures and nothing else."""
import ast
import os


def body_problem(node):
    """Return why a function body is not exactly `raise NotImplementedError`, or '' when it is."""
    only = node.body[0] if len(node.body) == 1 else None
    if isinstance(only, ast.Raise) and only.cause is None and isinstance(only.exc, ast.Name) \
            and only.exc.id == "NotImplementedError":
        return ""
    return f"function {node.name!r} (line {node.lineno}) has a body other than exactly `raise NotImplementedError`"


def statement_problem(node, in_class):
    """Return why a statement does not belong in a stub file, or '' when it does."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return ""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return body_problem(node)
    if isinstance(node, ast.ClassDef):
        for inner in node.body:
            problem = statement_problem(inner, True)
            if problem:
                return problem
        return ""
    if in_class and isinstance(node, ast.AnnAssign) and node.value is None:
        return ""
    return f"line {node.lineno} is logic ({type(node).__name__}), not a signature"


def stub_refusal(repo, names):
    """Return why the named stub files are refused, or '' when each holds only signature-only stubs."""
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
        for node in tree.body:
            problem = statement_problem(node, False)
            if problem:
                return f"--stub {name!r} is not a signature-only stub: {problem}"
    return ""
