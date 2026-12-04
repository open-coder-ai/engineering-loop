"""Choose which tests a CI run executes: the tier from the event, and for a draft the modules the change maps to."""
import argparse
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_shards  # noqa: E402  (the shard tool beside this one: module names and measured seconds)
MAP = os.path.join(HERE, "test_map.json")
FULL_SHARDS = 16  # the whole suite is always this many shards
SECONDS_PER_SHARD = 120  # a subset gets one shard per this many estimated seconds, so start-up is not most of a job
MAPPED_ROOTS = ("plugins/engineering-loop/scripts", "tools", ".github/workflows")


def load_map(path=MAP):
    """Return the committed mapping: {"core", "whole", "docs": {"paths", "modules"}, "paths": {glob: [modules]}}."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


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


def plan(event, draft, changed, mapping, everything, times=None):
    """Return {"tier", "modules" (None: all), "count", "reason"} for a run.

    Only a push to a pull request that is still a draft runs less than everything; `changed` is the list of changed
    paths, or None when they could not be found. A path with no mapping selects the whole suite.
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
        if not hits:
            return {**whole, "reason": f"{quote(path)} has no mapping to test modules"}
        for modules in hits:
            selected |= set(modules)
    selected |= set(mapping["core"])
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


def derive(root=ROOT):
    """Return {path glob: [test modules that name that file]} for every file under MAPPED_ROOTS."""
    tests = os.path.join(root, "tests")
    sources = {}
    for name in sorted(os.listdir(tests)):
        if re.fullmatch(r"test_\w+\.py", name):
            with open(os.path.join(tests, name), encoding="utf-8") as handle:
                sources[name[:-3]] = handle.read()
    found = {}
    for top in MAPPED_ROOTS:
        for name in sorted(os.listdir(os.path.join(root, top))):
            if name == "__pycache__":
                continue
            folder = os.path.isdir(os.path.join(root, top, name))
            word = name if folder else os.path.splitext(name)[0] if name.endswith(".py") else name
            pattern = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
            key = f"{top}/{name}" + ("/**" if folder else "")
            found[key] = [module for module, text in sources.items() if pattern.search(text)]
    return found


def render(mapping):
    """Return the mapping as the text of tools/test_map.json: one line for each list, one for each path."""
    paths = [f"  {json.dumps(key)}: {json.dumps(mapping['paths'][key])}" for key in mapping["paths"]]
    docs = mapping["docs"]
    return "\n".join([
        "{", f' "core": {json.dumps(mapping["core"])},', f' "whole": {json.dumps(mapping["whole"])},', ' "docs": {',
        f'  "paths": {json.dumps(docs["paths"])},', f'  "modules": {json.dumps(docs["modules"])}', " },",
        ' "paths": {', ",\n".join(paths), " }", "}", ""])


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
                        help="add to tools/test_map.json the modules that name each file")
    args = parser.parse_args(argv)
    if args.derive:
        print(json.dumps(derive(), indent=1))
        return 0
    if args.update_map:
        text = render(updated(load_map(), derive()))
        with open(MAP, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return 0
    if not args.event:
        parser.error("--event is required")
    changed = None
    if args.changed:
        with open(args.changed, "rb") as handle:
            changed = [item.decode("utf-8", "replace") for item in handle.read().split(b"\0") if item]
    everything = test_shards.modules()
    mapping = updated(load_map(), derive())  # a test module added since the file was written still counts
    result = plan(args.event, args.draft == "true", changed, mapping, everything, test_shards.load_times())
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
