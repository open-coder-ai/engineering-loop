"""Read what each known test runner ran, from the file its reporter wrote: never from what a test prints."""
import json
import os
import re

from loop_md import read_text


def forward(path, tree):
    """Return a runner's path relative to the tree, with forward slashes; "" for none."""
    if not path:
        return ""
    if os.path.isabs(path):
        path = os.path.relpath(os.path.realpath(path), os.path.realpath(tree))
    return path.replace("\\", "/")


def row(file, path, name, status, err=""):
    """Return one test's result."""
    return {"file": file, "path": path, "name": name, "status": status, "err": err}


def cut(path):
    """Say whether a reporter saw its runner stop at a failure before every test had run."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return any(line.startswith('{"cut"') for line in handle)
    except OSError:
        return False


def reported(path, tree):
    """Read the reporters' file: (tests, {file or module: load error}, whether every started run ended)."""
    tests, loads, noise, started, ended = [], {}, {}, 0, 0
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return [], {}, True
    for line in lines:
        try:
            found = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if "cut" in found or "claim" in found:
            continue
        if "start" in found:
            started += 1
        elif "end" in found:
            ended += 1 if found["end"] != "node" else 0
        elif "noise" in found:
            name = forward(found["noise"], tree)
            noise[name] = (noise.get(name, "") + found["err"])[-3000:]
        elif "load" in found:
            name = found["load"]
            loads[name if "::" in name else forward(name, tree)] = found.get("err", "")
        else:
            tests.append(row(forward(found["file"], tree), found["path"], found["name"], found["status"],
                             found.get("err", "")))
    loads = {name: f"{noise.get(name, '')}\n{err}" for name, err in loads.items()}
    return tests, loads, ended >= started


STATUSES = {"passed": "pass", "failed": "fail", "pending": "skip", "skipped": "skip", "todo": "skip",
            "disabled": "skip"}


def jest_json(path, tree):
    """Read jest's or vitest's --json file: (tests, load errors), or None when there is none."""
    try:
        with open(path, encoding="utf-8") as handle:
            files = json.load(handle)["testResults"]
        tests, loads = [], {}
        for suite in files:
            file = forward(suite["name"], tree)
            if not suite["assertionResults"] and suite.get("status") == "failed":
                loads[file] = str(suite.get("message", ""))[-3000:]
            tests += [row(file, list(one.get("ancestorTitles", [])), one["title"],
                          STATUSES.get(one["status"], "fail"), "\n".join(one.get("failureMessages") or [])[-3000:])
                      for one in suite["assertionResults"]]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return tests, loads


GO_ERROR = re.compile(r"^(?:\./)?([\w./-]+\.go):\d+:\d+: (.*)$")


def modules(tree):
    """Return {go module's name: its folder} of the go.mod files to three levels."""
    found = {}
    for where, folders, names in os.walk(tree):
        inside = os.path.relpath(where, tree).replace("\\", "/")
        deep = inside.count("/") >= 2
        folders[:] = [] if deep else [name for name in folders if name not in ("node_modules", "vendor", ".git")]
        if "go.mod" in names:
            name = re.search(r"(?m)^module\s+(\S+)", read_text(os.path.join(where, "go.mod")))
            found.update({name.group(1): "" if inside == "." else inside} if name else {})
    return found


def go_json(out, module):
    """Read `go test -json` output: (tests, {package folder: build error}, whether it was go's).

    `module`: the module's name, or {name: folder} of several."""
    tests, outputs, builds, loads, seen = [], {}, {}, {}, False
    places = module if isinstance(module, dict) else {module: ""}

    def folder(package):
        package = package.split(" ")[0]
        near = max((name for name in places if name and f"{package}/".startswith(name + "/")), key=len, default=None)
        return package if near is None else (places[near] + package[len(near):]).strip("/")

    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
            action = event["Action"]
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        if not (event.get("Package") or event.get("ImportPath")):
            continue
        seen = True
        package = folder(event.get("Package") or event.get("ImportPath") or "")
        name = event.get("Test")
        if action == "build-output":
            builds[package] = (builds.get(package, "") + event.get("Output", ""))[-6000:]
        elif action == "output" and name:
            outputs[(package, name)] = (outputs.get((package, name), "") + event.get("Output", ""))[-3000:]
        elif action in ("pass", "fail", "skip") and name:
            chain = name.split("/")
            tests.append(row(package, chain[:-1], chain[-1], action, outputs.get((package, name), "")))
        elif action == "fail" and (event.get("FailedBuild") or package in builds):
            failed = folder(event.get("FailedBuild") or "") or package
            loads[package] = builds.get(failed, builds.get(package, "build failed"))[-3000:]
    return tests, loads, seen


CARGO_TARGET = re.compile(r"^\s*(?:Running (?:unittests )?(\S+\.rs)|Doc-tests (\S+))")
CARGO_TEST = re.compile(r"^test (.+?)(?: - should panic)? \.\.\. (ok|FAILED|ignored)\b")
CARGO_SECTION = re.compile(r"^---- (.+?) stdout ----$")


def cargo_text(out):
    """Read `cargo test` output: (tests, {"": build error}, whether it was cargo's)."""
    tests, errors, target, current, section, built, listing = {}, {}, "", None, False, [], True
    for line in out.splitlines():
        if found := CARGO_TARGET.match(line):
            target, listing = (found.group(1) or "").replace("\\", "/"), True
        elif line.startswith("running "):
            listing = True
        elif found := CARGO_SECTION.match(line):
            current, listing, section = found.group(1), False, True
        elif line.startswith(("failures:", "successes:")):
            listing, current = False, None
        elif line.startswith("test result:"):
            listing, current = False, None
        elif listing and (found := CARGO_TEST.match(line)):
            chain = found.group(1).split("::")
            status = {"ok": "pass", "FAILED": "fail", "ignored": "skip"}[found.group(2)]
            key = (target, found.group(1))
            if key not in tests or status == "fail":
                tests[key] = row(target, chain[:-1], chain[-1], status)
        elif current:
            errors[current] = (errors.get(current, "") + line + "\n")[-3000:]
        elif line.startswith("error") or built:
            built.append(line)
    for (_, name), test in tests.items():
        test["err"] = errors.get(name, "")
    failed = "could not compile" in out
    loads = {"": "\n".join(built)[-6000:]} if failed else {}
    return list(tests.values()), loads, bool(tests) or failed or section or "test result:" in out
