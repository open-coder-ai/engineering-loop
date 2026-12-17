"""Choose which tests a CI run executes: the tier from the event, and for a draft the modules the change maps to."""
import argparse
import ast
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_shards  # noqa: E402  (the shard tool beside this one: module names and measured seconds)
MAP = os.path.join(HERE, "test_map")  # a folder of small text files, one module per line (see load_map)
FULL_SHARDS = 16  # the whole suite is always this many shards
SECONDS_PER_SHARD = 120  # a subset gets one shard per this many estimated seconds, so start-up is not most of a job
MAPPED_ROOTS = ("plugins/engineering-loop/scripts", "tools", ".github/workflows")


def read_lines(path):
    """Return the non-empty lines of a text file, in file order."""
    with open(path, encoding="utf-8", newline="") as handle:
        return [line for line in handle.read().split("\n") if line]


def source_key(name):
    """Return the glob a file under paths/ stands for: `<glob>.txt`, and `<folder>/@.txt` for `<folder>/**`."""
    stem = name[:-4]
    return stem[:-1] + "**" if stem.endswith("/@") else stem


def load_map(path=None):
    """Return the committed mapping: {"core", "whole", "docs": {"paths", "modules"}, "paths": {glob: [modules]}}.

    tools/test_map/ (MAP, or the folder given) holds core.txt, whole.txt, docs-paths.txt and docs-modules.txt, and
    for each source a file paths/<source>.txt (paths/<folder>/@.txt for a folder glob). Every file lists one module
    or glob a line, so two pull requests that add different modules, or different sources, merge without a conflict.
    """
    path = path or MAP
    found = {}
    top = os.path.join(path, "paths")
    for base, _, names in os.walk(top):
        for name in names:
            relative = os.path.relpath(os.path.join(base, name), top).replace(os.sep, "/")
            if not name.endswith(".txt"):
                raise ValueError(f"tools/test_map/paths/{relative} is not a .txt file")
            found[source_key(relative)] = read_lines(os.path.join(base, name))
    return {"core": read_lines(os.path.join(path, "core.txt")), "whole": read_lines(os.path.join(path, "whole.txt")),
            "docs": {"paths": read_lines(os.path.join(path, "docs-paths.txt")),
                     "modules": read_lines(os.path.join(path, "docs-modules.txt"))},
            "paths": dict(sorted(found.items(), key=lambda item: (item[0].startswith("."), item[0])))}


def matches(pattern, path):
    """Say whether a path fits a glob in which `*` stays inside one folder and `**` crosses folders."""
    table = {"\\*\\*": ".*", "\\*": "[^/]*", "\\?": "[^/]"}
    regex = re.sub(r"\\\*\\\*|\\\*|\\\?", lambda found: table[found.group()], re.escape(pattern))
    return re.fullmatch(regex, path) is not None


def test_module(path, root=ROOT):
    """Return the module name when the path is an existing tests/test_*.py file, else None."""
    name = re.fullmatch(r"tests/(test_\w+)\.py", path)
    return name.group(1) if name and os.path.isfile(os.path.join(root, path)) else None


def quote(text, limit=80):
    """Return text safe for one line of a log or of $GITHUB_OUTPUT: JSON-escaped and cut at the limit."""
    return json.dumps(text if len(text) <= limit else text[:limit] + "...")


def node_of(path):
    """Return the node of a path in the dependency graph: a script, tool or data file, or the folder holding it."""
    for top in MAPPED_ROOTS[:2]:
        if path.startswith(top + "/"):
            parts = path[len(top) + 1:].split("/")
            return f"{top}/{parts[0][:-3] if parts[0].endswith('.py') and len(parts) == 1 else parts[0]}"
    return None


def strings(tree):
    """Return the string constants of a parsed file that are not docstrings (a comment or a docstring names nothing)."""
    skip = {id(item.body[0].value) for item in ast.walk(tree)
            if isinstance(item, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and item.body and isinstance(item.body[0], ast.Expr) and isinstance(item.body[0].value, ast.Constant)}
    return [item.value for item in ast.walk(tree)
            if isinstance(item, ast.Constant) and isinstance(item.value, str) and id(item) not in skip]


def importers(root=ROOT):
    """Return {node: nodes that depend on it}: those that import it and those whose source text names it.

    A script or tool depends on another file of scripts/ or tools/ (any extension, or a folder) when it imports it or
    a string in its code holds the file's name (a script's name without `.py`), which also covers a data file it
    reads and a script it runs as a subprocess. Raises SyntaxError, OSError or ValueError when a file cannot be read
    or parsed, and the caller then runs the whole suite.
    """
    nodes = {}
    for top in MAPPED_ROOTS[:2]:
        for name in sorted(os.listdir(os.path.join(root, top))):
            if name != "__pycache__":
                nodes[f"{top}/{name[:-3] if name.endswith('.py') else name}"] = (top, name)
    sources, graph = {}, {}
    for node, (top, name) in nodes.items():
        folder = os.path.isdir(os.path.join(root, top, name))
        files = [os.path.join(top, name)] if name.endswith(".py") else [
            os.path.join(base, file) for base, _, found in os.walk(os.path.join(root, top, name))
            for file in found if file.endswith(".py")] if folder else []
        texts = []
        for file in sorted(files):
            with open(file if os.path.isabs(file) else os.path.join(root, file), encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), file)
            texts += strings(tree)
            for item in ast.walk(tree):
                names = [alias.name for alias in item.names] if isinstance(item, ast.Import) else (
                    [item.module or ""] if isinstance(item, ast.ImportFrom) and not item.level else [])
                for dotted in names:
                    target = f"{top}/{dotted.split('.')[0]}"
                    if target in nodes and target != node:
                        graph.setdefault(target, set()).add(node)
        text = "\n".join(texts)
        sources[node] = (text, set(re.findall(r"\w+", text)))
    for node, (text, words) in sources.items():
        for target, (_, name) in nodes.items():
            word = target.rsplit("/", 1)[1] if name.endswith(".py") else name
            if target != node and (word in words if word.isidentifier() else word in text):
                graph.setdefault(target, set()).add(node)
    return graph


def reaching(node, graph):
    """Return the node and every node that imports it, directly or through others (a cycle ends)."""
    seen, todo = {node}, [node]
    while todo:
        for user in graph.get(todo.pop(), ()):
            if user not in seen:
                seen.add(user)
                todo.append(user)
    return seen


def plan(event, draft, changed, mapping, everything, times=None, graph=None):
    """Return {"tier", "modules" (None: all), "count", "reason"} for a run.

    Only a push to a pull request that is still a draft runs less than everything; `changed` is the list of changed
    paths, or None when they could not be found. A path with no mapping selects the whole suite. `graph` is
    importers(): a change to a script or data file also selects the modules mapped to everything that imports it or
    names it, and when that reaches more than half the suite the whole suite runs; a data file nothing names runs the
    whole suite; None skips this, False (a file did not parse) runs the whole suite for any script or tool.
    """
    whole = {"tier": "full", "modules": None, "count": FULL_SHARDS, "reason": ""}
    if event != "pull_request" or not draft:
        return {**whole, "reason": "main, a run by hand and a pull request ready for review run the whole suite"}
    if changed is None:
        return {**whole, "reason": "the changed files could not be listed"}
    for path in changed:
        if any(matches(glob, path) for glob in mapping["whole"]):
            return {**whole, "reason": f"{quote(path)} decides which tests run, so every test runs"}
    docs, selected = mapping["docs"], set()
    rest = [path for path in changed if not any(matches(glob, path) for glob in docs["paths"])]
    if changed and not rest:
        reason = "only docs, Markdown and figure files"
        return sized({"tier": "docs", "modules": set(docs["modules"]), "reason": reason}, everything, times)
    if len(rest) < len(changed):
        selected |= set(docs["modules"])
    for path in rest:
        if test_module(path):
            selected.add(test_module(path))
            continue
        hits = [mapping["paths"][glob] for glob in mapping["paths"] if mapping["paths"][glob] and matches(glob, path)]
        node = node_of(path)
        if node and graph is False:
            return {**whole, "reason": "a script or tool could not be parsed for its dependencies"}
        known = isinstance(graph, dict)
        reach = reaching(node, graph) if node and known else set()
        if known and node and len(reach) == 1 and "." in node.rsplit("/", 1)[1]:
            return {**whole, "reason": f"{quote(path)} is a data file that no script or tool names"}
        if not hits and len(reach) <= 1:
            return {**whole, "reason": f"{quote(path)} has no mapping to test modules"}
        for modules in hits:
            selected |= set(modules)
        for user in reach:
            for glob, modules in mapping["paths"].items():
                if any(matches(glob, option) for option in (user + ".py", user, user + "/_")):
                    selected |= set(modules)
    selected |= set(mapping["core"])
    if len(selected) * 2 > len(everything):
        return {**whole, "reason": f"the changes reach {len(selected)} of {len(everything)} test modules, "
                                   "more than half, through the files and what depends on them"}
    return sized({"tier": "draft", "modules": selected, "reason": f"{len(changed)} changed files and the core set"},
                 everything, times)


def sized(result, everything, times):
    """Return the result with its modules sorted, checked against the suite, and the shard count it needs."""
    modules = sorted(result["modules"])
    missing = sorted(set(modules) - set(everything))
    if missing:
        return {"tier": "full", "modules": None, "count": FULL_SHARDS,
                "reason": f"the mapping names modules that do not exist: {quote(' '.join(missing))}"}
    total = sum(test_shards.estimates(modules, times).values())
    count = max(1, min(len(modules), FULL_SHARDS, math.ceil(total / SECONDS_PER_SHARD)))
    return {**result, "modules": modules, "count": count}


def derive(root=ROOT, extra=()):
    """Return {path glob: [test modules that name that file]} for every file under MAPPED_ROOTS, and for each
    path in `extra` (a key of the committed map beyond those roots, such as a hook, skill or template) that exists."""
    tests = os.path.join(root, "tests")
    sources = {}
    for name in sorted(os.listdir(tests)):
        if re.fullmatch(r"test_\w+\.py", name):
            with open(os.path.join(tests, name), encoding="utf-8") as handle:
                text = handle.read()
            sources[name[:-3]] = (text, set(re.findall(r"\w+", text)))
    entries = []
    for top in MAPPED_ROOTS:
        entries += [(top, name) for name in sorted(os.listdir(os.path.join(root, top))) if name != "__pycache__"]
    for key in sorted(extra):
        top, _, name = key[:-3 if key.endswith("/**") else None].rpartition("/")
        if os.path.exists(os.path.join(root, *top.split("/"), name)) and (top, name) not in entries:
            entries.append((top, name))
    found = {}
    for top, name in entries:
        folder = os.path.isdir(os.path.join(root, *top.split("/"), name))
        word = name if folder else os.path.splitext(name)[0] if name.endswith(".py") else name
        pattern = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
        key = f"{top + '/' if top else ''}{name}" + ("/**" if folder else "")
        found[key] = [module for module, (text, words) in sources.items()
                      if (word in words if word.isidentifier() else word in text and pattern.search(text))]
    return found


def mapped_beyond_roots(mapping):
    """Return the committed map's keys that lie outside MAPPED_ROOTS: their entries are refreshed as well."""
    return [key for key in mapping["paths"]
            if not any(key.startswith(top + "/") for top in MAPPED_ROOTS)]


def refreshed(mapping):
    """Return the mapping with every entry it holds, under MAPPED_ROOTS or beyond, updated from the tests."""
    return updated(mapping, derive(extra=mapped_beyond_roots(mapping)))


def check_names(mapping):
    """Raise ValueError naming the sources whose files would collide: a source called `@`, or names alike in case."""
    seen = {}
    for key in mapping["paths"]:
        name = (key[:-2] + "@" if key.endswith("/**") else key).lower()
        seen.setdefault(name, []).append(key)
    clash = [keys for keys in seen.values() if len(keys) > 1]
    odd = [key for key in mapping["paths"] if key == "@" or key.endswith("/@")]
    if clash or odd:
        named = sorted({key for keys in clash for key in keys} | set(odd))
        raise ValueError("these sources need one file each but would share a file or use the reserved name @: "
                         + ", ".join(named))


def render(mapping):
    """Return {path under tools/test_map/: text} for the mapping: one module or glob for each line."""
    check_names(mapping)
    def text(lines):
        return "".join(f"{line}\n" for line in lines)
    files = {"core.txt": text(mapping["core"]), "whole.txt": text(mapping["whole"]),
             "docs-paths.txt": text(mapping["docs"]["paths"]), "docs-modules.txt": text(mapping["docs"]["modules"])}
    for key, modules in mapping["paths"].items():
        files[f"paths/{key[:-2] + '@' if key.endswith('/**') else key}.txt"] = text(modules)
    return files


def write_map(mapping, path=None):
    """Write the mapping as the files of tools/test_map/, and remove the source files that it no longer holds."""
    path = path or MAP
    files = render(mapping)
    for name, text in files.items():
        target = os.path.join(path, *name.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    for base, _, names in os.walk(os.path.join(path, "paths")):
        for name in names:
            relative = os.path.relpath(os.path.join(base, name), path).replace(os.sep, "/")
            if relative not in files:
                os.remove(os.path.join(base, name))


def updated(mapping, derived):
    """Return the mapping with every module that names a file added to that file's entry (none is removed)."""
    paths = dict(mapping["paths"])
    for key, names in derived.items():
        if names and not any(matches(glob, key) for glob in mapping["whole"]):
            paths[key] = sorted(set(paths.get(key, [])) | set(names))
    return {**mapping, "paths": dict(sorted(paths.items(), key=lambda item: (item[0].startswith("."), item[0])))}


def main(argv):
    """Print the plan as key=value lines for $GITHUB_OUTPUT; exit 2 on a bad call."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default="", help="github.event_name")
    parser.add_argument("--draft", default="", help="github.event.pull_request.draft: true or false")
    parser.add_argument("--changed", help="NUL-separated changed paths (git diff -z); absent: unknown")
    parser.add_argument("--derive", action="store_true", help="print the modules that name each mapped file, as JSON")
    parser.add_argument("--update-map", action="store_true",
                        help="add to tools/test_map/ the modules that name each file")
    args = parser.parse_args(argv)
    try:
        return run(args, parser)
    except ValueError as error:
        print(f"select_tests: {error}", file=sys.stderr)
        return 2


def run(args, parser):
    """Do what the arguments ask and return the exit status; ValueError is a mapping that cannot be used."""
    if args.derive:
        print(json.dumps(derive(), indent=1))
        return 0
    if args.update_map:
        write_map(refreshed(load_map()))
        return 0
    if not args.event:
        parser.error("--event is required")
    changed = None
    if args.changed:
        with open(args.changed, "rb") as handle:
            changed = [item.decode("utf-8", "replace") for item in handle.read().split(b"\0") if item]
    everything = test_shards.modules()
    mapping = refreshed(load_map())  # a test module added since the file was written still counts
    try:
        graph = importers()
    except (SyntaxError, ValueError, OSError):
        graph = False
    result = plan(args.event, args.draft == "true", changed, mapping, everything, test_shards.load_times(), graph)
    names = result["modules"]
    print(f"tier={result['tier']}")
    print(f"modules={'' if names is None else ' '.join(names)}")
    print(f"count={result['count']}")
    print(f"shards={json.dumps(list(range(result['count'])))}")
    count = len(everything) if names is None else len(names)
    print(f"summary=tier {result['tier']}: {count} test modules in {result['count']} shards ({result['reason']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
