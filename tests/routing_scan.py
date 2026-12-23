"""Find every place a script starts a process, by the syntax tree: the module's imports and assignments are followed,
so an aliased import, a name bound to subprocess.run, a program in a constant or built list, shutil.which, os.execvp,
asyncio and pty all count, whatever their argv."""
import ast
import fnmatch
import os

STARTERS = ("subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
            "subprocess.Popen", "subprocess.getoutput", "subprocess.getstatusoutput", "os.system", "os.popen",
            "os.exec*", "os.spawn*", "os.posix_spawn*", "os.startfile", "pty.spawn", "pty.fork",
            "asyncio.create_subprocess_*", "asyncio.subprocess.create_subprocess_*", "webbrowser.open*",
            "_posixsubprocess.fork_exec")
ALIASES = ("RAW_RUN", "RUN_PROCESS", "run_ended")  # names this repo binds to subprocess.run in one module and calls from others
STARTER_METHODS = ("subprocess_exec", "subprocess_shell")  # loop.subprocess_exec(...) on any object
MODULES = {"subprocess", "os", "pty", "asyncio", "webbrowser", "multiprocessing", "_posixsubprocess", "_subprocess"}
DYNAMIC = ("__import__", "import_module", "getattr")


def dotted(node, bound):
    """Return the origin of a Name or Attribute chain as a dotted string, following the module's aliases, else None."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = dotted(node.value, bound)
        return f"{base}.{node.attr}" if base else None
    return None


def is_starter(name):
    """Say whether a dotted origin names a function that starts a process."""
    return bool(name) and (any(fnmatch.fnmatchcase(name, pattern) for pattern in STARTERS)
                           or name.rsplit(".", 1)[-1] in ALIASES)


def bindings(tree):
    """Return {local name: dotted origin} for the module's imports and for names it assigns from a dotted name."""
    bound = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name == "*":
                    bound.update({f"*{node.module}": node.module})
                else:
                    bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    for _ in range(3):  # NAME = subprocess.run, then OTHER = NAME
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute)):
                origin = dotted(node.value, bound)
                if origin and origin != node.value.__dict__.get("id"):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and (is_starter(origin) or origin in bound.values()):
                            bound[target.id] = origin
    return bound


def starred(bound):
    """Return the modules imported with `from m import *`: every name in them could be a starter."""
    return {name[1:] for name in bound if name.startswith("*")}


def hardened_names(function):
    """Return the names a function binds from loop_paths.harden(...) (the argv it then starts a process with)."""
    found = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            called = node.value.func
            if (called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")) == "harden":
                for target in node.targets:
                    found |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
    return found


def starts(path=None, source=None):
    """Return [(function, line, routed, what)] for each reference to a process-starting function in a file: a call or
    just a mention (a name bound to subprocess.run, a function passed on). `routed` is True for a call whose first
    argument is a name bound from loop_paths.harden(...) in the same function."""
    if source is None:
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
    tree = ast.parse(source)
    bound = bindings(tree)
    stars = starred(bound)
    found, seen = [], set()

    def named(node):
        """Return the dotted origin if a node is a reference to a starter, else None."""
        origin = dotted(node, bound)
        if is_starter(origin):
            return origin
        if isinstance(node, ast.Name) and node.id in {n for m in stars for n in ("run", "call", "Popen", "system",
                                                                                 "popen", "check_output", "check_call",
                                                                                 "execv", "execvp", "spawnv", "spawn")}:
            return node.id
        if isinstance(node, ast.Attribute) and node.attr in STARTER_METHODS:
            return f"<object>.{node.attr}"
        return None

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node
        if isinstance(node, (ast.Name, ast.Attribute)) and not isinstance(getattr(node, "ctx", None), ast.Store):
            origin = named(node)
            if origin and (id(node)) not in seen:
                for inner in ast.walk(node):
                    seen.add(id(inner))  # a dotted chain is one reference, not one for each of its parts
                found.append((function, node, origin))
        if isinstance(node, ast.Call):
            callee = dotted(node.func, bound)
            if callee in ("__import__", "importlib.import_module") and node.args \
                    and isinstance(node.args[0], ast.Constant) and str(node.args[0].value).split(".")[0] in MODULES:
                found.append((function, node, f"dynamic import of {node.args[0].value}"))
            if callee == "getattr" and node.args and dotted(node.args[0], bound) in MODULES:
                found.append((function, node, f"getattr on {dotted(node.args[0], bound)}"))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, None)
    calls = {id(node.func): node for node in ast.walk(tree) if isinstance(node, ast.Call)}
    result = []
    for function, node, origin in found:
        scope = function if function is not None else tree
        call = calls.get(id(node))
        routed = False
        if call is not None and call.args:
            first = call.args[0]
            routed = isinstance(first, ast.Name) and first.id in hardened_names(scope)
        elif call is not None:
            first = next((kw.value for kw in call.keywords if kw.arg == "args"), None)
            routed = isinstance(first, ast.Name) and first.id in hardened_names(scope)
        result.append((function.name if function is not None else "<module>", node.lineno, routed, origin))
    return sorted(set(result), key=lambda item: (item[1], item[3]))


def files(root, scripts, tools):
    """Return every Python file of the plugin's scripts (any depth) and of tools/, sorted."""
    found = []
    for base in (scripts, tools):
        for folder, _, names in os.walk(base):
            found += [os.path.join(folder, name) for name in names if name.endswith(".py")]
    return sorted(found)
