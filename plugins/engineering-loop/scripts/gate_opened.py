"""Gate: what a short python script writes, where every write of it is an open() of a plain name; else unknown.

A script that reads a settings file and writes a report names both. Its report is the only thing it writes, which
can be told only for a script that does nothing but read, format and write through open()."""
import ast
import builtins

import gate_judge_specs_code as code

# the calls that change nothing but a handle open() gave, or text and containers in memory
NAMES = frozenset(("open", "print", "len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "sorted",
                   "range", "enumerate", "min", "max", "sum", "isinstance", "any", "all", "zip", "repr"))
METHODS = frozenset(("read", "readline", "readlines", "write", "writelines", "close", "load", "loads", "dump", "dumps",
                     "get", "items", "keys", "values", "expanduser", "join", "format", "split", "splitlines", "strip",
                     "append", "sort", "startswith", "endswith", "exists"))
MODULES = frozenset(("json", "os", "sys", "re"))


def paths(command):
    """Return the names a command's script opens to write, or None where it may write in any other way."""
    found = next((match for match in (form.match(command) for form in code.COMMAND) if match), None)
    if found is None or len(command) > code.LIMIT:
        return None
    end = found.groupdict().get("end")
    if end and (not code.only_shows(found.group("after"), found.group("tail") or "")
                or end in found.group("code").split("\n")):
        return None
    top = "\n".join(found.group("code").split("\n")[:2])
    if any(name.lower().replace("_", "-") != "utf-8" for name in code.CODING.findall(top)):
        return None  # python would read another text than this one
    try:
        tree = ast.parse(found.group("code"))
    except (SyntaxError, ValueError, RecursionError):
        return None
    return written(tree)


def written(tree):
    """Return paths()' answer for a parsed script."""
    called, found = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) or isinstance(node, ast.Import) and any(
                alias.asname or alias.name not in MODULES for alias in node.names):
            return None
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            return None
        if not isinstance(node, ast.Call):
            continue
        called.add(node.func)
        if isinstance(node.func, ast.Name) and node.func.id in NAMES:
            if node.func.id == "open" and code.opens_to_write(node):
                name = code.text_of(node.args[0]) if node.args else None
                if name is None:
                    return None
                found.append(name)
        elif not (isinstance(node.func, ast.Attribute) and node.func.attr in METHODS):
            return None
    chained = {node.value for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    for node in ast.walk(tree):  # a function handed on, or one under another name, is called unseen
        if isinstance(node, ast.Attribute) and node not in called and node not in chained:
            return None
        if not isinstance(node, ast.Name):
            continue
        if node.id in NAMES and (not isinstance(node.ctx, ast.Load) or node.id == "open" and node not in called):
            return None
        if node.id not in NAMES and (node.id.startswith("__") or hasattr(builtins, node.id)):
            return None
    return found
