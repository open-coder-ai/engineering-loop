"""An old test whose own lines can stand: its import, fixture, case table or golden file had to change.

It expects the same when only the names that reach it differ, and each old name is really gone. Anything else that
differs is a changed expectation: excused only when the test as it now stands is red without the change.
"""
import ast
import posixpath
import re

import lean_facts_red as red

NAMED = re.compile(r"\b(id|attr|name|arg|asname|module)='([^']*)'")
SETUPS = ("setUp", "setUpClass", "setup_method", "setup_class", "asyncSetUp")


def _tables(tree):
    """Return ({name: node} of the file's defs and values, {name: module} of its imports)."""
    defined, imported = {}, {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in getattr(node, "targets", None) or [node.target]:
                if isinstance(target, ast.Name):
                    defined[target.id] = node
        elif isinstance(node, ast.Import):
            imported.update({a.asname or a.name.split(".")[0]: a.name for a in node.names})
        elif isinstance(node, ast.ImportFrom):
            imported.update({a.asname or a.name: node.module or "" for a in node.names})
    return defined, imported


def _closure(source, chain):
    """Return (the test and all it reaches in its file as nodes, its imports), or None."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    defined, imported = _tables(tree)
    body, held = tree.body, []
    for part in chain[:-1]:
        owner = next((n for n in body if getattr(n, "name", None) == part), None)
        if owner is None:
            return None
        held += owner.decorator_list
        held += [n for n in owner.body if isinstance(n, ast.Assign) or getattr(n, "name", "") in SETUPS]
        body = owner.body
    name = re.sub(r"\[.*\]$", "", chain[-1])
    test = next((n for n in body if getattr(n, "name", None) == name), None)
    if test is None:
        return None
    found, seen = [test, *held], {name}
    for node in found:  # grows while it is read
        for each in ast.walk(node):
            used = getattr(each, "id", None) or (each.arg if isinstance(each, ast.arg) else None)
            if used in defined and used not in seen:
                seen.add(used)
                found.append(defined[used])
    return found, imported


def _shape(node):
    """Return (the node's dump with every name blanked, the names in order)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node):
        node = type(node)(**{**dict(ast.iter_fields(node)), "body": node.body[1:]})
    text = ast.dump(node)
    return NAMED.sub(r"\1=?", text), [found[1] for found in NAMED.findall(text)]


def _defines(text, name):
    return bool(re.search(rf"(?m)^\s*(?:(?:async\s+)?def|class)\s+{re.escape(name)}\b|^{re.escape(name)}\s*[:=]", text))


def _module_file(module):
    return module.replace(".", "/") + ".py"


def _gone(name, module, now, sources):
    """Say whether an old name can't be reached the old way any more."""
    held = [now(_module_file(module))] if module else []
    return not now(_module_file(name)) and not any(_defines(text, name) for text in [*held, *map(now, sources)])


def same_python(was, body, chain, now, sources, side):
    """Say whether the test of `body` expects what the one of `was` did; `sources`: changed files that are no test's."""
    old, new = _closure(was, chain), _closure(body, chain)
    if not old or not new or len(old[0]) != len(new[0]):
        return False
    pairs = []
    for one, two in zip(old[0], new[0]):
        (shape, names), (other, renamed) = _shape(one), _shape(two)
        if shape != other or len(names) != len(renamed):
            return False
        pairs += zip(names, renamed)
    for name, fresh in set(pairs):
        module, other = old[1].get(name), new[1].get(fresh)
        if module is not None and other is not None and module != other:
            if side(_module_file(other)) or (now(_module_file(module)) and _defines(now(_module_file(module)), name)):
                return False
        elif name != fresh and not _gone(name, module, now, sources):
            return False
    return True


def reads_data(body, files):
    """Say whether the test file names one of these changed data files."""
    return any(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", body) for path in files
               for word in (posixpath.basename(path), posixpath.splitext(posixpath.basename(path))[0]))


def excuses(name, path, chain, texts, evidence):
    """Return "same", "changed" or "" for a broken old test the builder says it altered; `texts`: (now, at the base).

    "same": it passes and expects what it did. "changed": it passes and is red without the change, so it asks for
    what the change brings; a second reader judges whether the request asked for that.
    """
    now, old = texts[0](path), texts[1](path)
    plain = "::".join([path, *chain[:-1], re.sub(r"\[.*\]$", "", chain[-1])])
    results = evidence.found(evidence.now, plain)
    if not now or not old or not results or any(result["status"] != "pass" for result in results):
        return ""
    data = [one for one in evidence.changed if evidence.side(one) and not one.endswith(".py")]
    if now == old and not data:
        return ""
    sources = [one for one in evidence.changed if not evidence.side(one)]
    if path.endswith(".py") and not reads_data(now, data):
        if same_python(old, now, chain, texts[0], sources, evidence.side):
            return "same"
    return "changed" if expects_otherwise(plain, path, evidence) else ""


def expects_otherwise(name, path, evidence):
    """Say whether the test ran without the change and failed for what came out, not for a name that was not there."""
    before = evidence.before.of(path)
    if before.silent():
        return False
    failed = [result for result in evidence.found(before, name) if result["status"] == "fail"]
    return any(missing and not names for missing, _, names in (evidence.judge(result["err"]) for result in failed))
