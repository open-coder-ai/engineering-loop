"""The reporters written into a clean copy's side folder: unittest, pytest and node:test say what they ran."""
import os

import lean_facts_runners

SHIM = r'''import atexit, json, os, sys, unittest

PATH = [os.environ.get("LEAN_REPORT")]

def claim():
    """The process that runs tests keeps the report to itself: a test that runs tests reports nothing."""
    PATH[0] = os.environ.pop("LEAN_REPORT", None) or PATH[0]

def say(row):
    path = PATH[0]
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

tree, origin = os.environ.get("LEAN_TREE"), os.environ.get("LEAN_ORIGIN")

def own(path):
    """Return a path's place in the original repository when it is the project's code, not an installed package."""
    try:
        inside = os.path.relpath(os.path.realpath(path), origin)
    except (ValueError, OSError):
        return None
    parts = inside.split(os.sep)
    if parts[0] == ".." or any(p in ("node_modules", ".venv", "venv", "vendor") or p.endswith("-packages")
                               for p in parts):
        return None
    if any(os.path.exists(os.path.join(origin, *parts[:at], "pyvenv.cfg")) for at in range(1, len(parts))):
        return None
    return inside

def outside():
    for module in list(sys.modules.values()):
        found = getattr(module, "__file__", None)
        if found and own(found):
            with open(os.environ.get("LEAN_OUTSIDE", os.devnull), "a", encoding="utf-8") as handle:
                handle.write(found + "\\n")
            return

if tree and origin:
    atexit.register(outside)
    sys.path[:] = [os.path.join(tree, own(entry)) if entry and own(entry) else entry for entry in sys.path]

if tree:
    at = next((i for i, entry in enumerate(sys.path) if "-packages" in entry), len(sys.path))
    sys.path[at:at] = [tree, os.path.join(tree, "src")]

def placed(path):
    """A file as the whole copy names it, wherever below it the runner stands."""
    return os.path.relpath(os.path.realpath(path), os.path.realpath(tree or "."))

def of(test):
    cls = type(test)
    found = getattr(sys.modules.get(cls.__module__), "__file__", "") or ""
    name = getattr(test, "_testMethodName", "") or str(test)
    if cls.__name__ == "_FailedTest":
        return {"load": name}
    if cls.__name__ == "_ErrorHolder":
        return {"file": "", "path": [], "name": str(test)}
    return {"file": placed(found) if found else "", "path": [cls.__qualname__], "name": name}

def hook(method, status):
    real = getattr(unittest.TestResult, method)
    def told(self, test, *rest):
        claim()
        row = of(test)
        row["status"] = status
        if rest and isinstance(rest[0], tuple):
            row["err"] = self._exc_info_to_string(rest[0], test)[-3000:]
        say(row)
        return real(self, test, *rest)
    setattr(unittest.TestResult, method, told)

for method, status in (("addSuccess", "pass"), ("addFailure", "fail"), ("addError", "fail"), ("addSkip", "skip"),
                       ("addExpectedFailure", "pass"), ("addUnexpectedSuccess", "fail")):
    hook(method, status)
real_sub = unittest.TestResult.addSubTest

def sub(self, test, subtest, err):
    if err is not None:
        row = of(test)
        row.update(status="fail", err=self._exc_info_to_string(err, test)[-3000:])
        say(row)
    return real_sub(self, test, subtest, err)

unittest.TestResult.addSubTest = sub
real_start, real_stop = unittest.TextTestRunner.run, None

def run(self, test):
    claim()
    say({"start": "unittest"})
    result = real_start(self, test)
    if getattr(result, "failfast", False) and result.shouldStop:
        say({"cut": "unittest"})
    say({"end": "unittest"})
    return result

unittest.TextTestRunner.run = run
here = os.path.dirname(os.path.abspath(__file__))
kept = list(sys.path)
sys.path = [entry for entry in sys.path if os.path.abspath(entry or ".") != here]
mine = sys.modules.pop("sitecustomize", None)
try:
    import sitecustomize
except ImportError:
    sys.modules["sitecustomize"] = mine
sys.path = kept
'''

PYTEST = r'''import json, os

PATH = [os.environ.get("LEAN_REPORT")]

def say(row):
    path = PATH[0]
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

ROOT = ["."]

def pytest_configure(config):
    ROOT[0] = str(config.rootpath)

def placed(part):
    """A runner's path, from its own root, as the whole copy names it: settings in a subfolder move the root."""
    tree = os.environ.get("LEAN_TREE")
    if not tree or not part:
        return part
    return os.path.relpath(os.path.realpath(os.path.join(ROOT[0], part)), os.path.realpath(tree)).replace(os.sep, "/")

def pytest_sessionstart(session):
    PATH[0] = os.environ.pop("LEAN_REPORT", None) or PATH[0]
    say({"start": "pytest"})

def pytest_sessionfinish(session):
    if session.shouldfail or session.shouldstop:
        say({"cut": "pytest"})
    say({"end": "pytest"})

def pytest_collectreport(report):
    if report.failed:
        path, mark, rest = report.nodeid.partition("::")
        say({"load": placed(path) + mark + rest, "err": str(report.longrepr)[-3000:]})

def pytest_runtest_logreport(report):
    if report.when != "call" and report.passed:
        return
    parts = report.nodeid.split("::")
    status = "fail" if report.failed else "skip" if report.skipped else "pass"
    if hasattr(report, "wasxfail"):
        status = "pass" if report.skipped else status
    say({"file": placed(parts[0]), "path": parts[1:-1], "name": parts[-1], "status": status,
         "err": report.longreprtext[-3000:] if report.failed else ""})
'''

NODE = r'''import {appendFileSync} from 'node:fs';
import {relative} from 'node:path';

const target = process.env.LEAN_REPORT;
const tree = process.env.LEAN_TREE || process.cwd();
delete process.env.LEAN_REPORT;
const say = (row) => target && appendFileSync(target, JSON.stringify(row) + '\n');

export default async function* lean(source) {
  const open = new Map();
  for await (const event of source) {
    const data = event.data || {};
    const file = data.file ? relative(tree, data.file) : '';
    if (event.type === 'test:start') {
      const stack = open.get(file) || [];
      stack.length = data.nesting;
      stack.push(data.name);
      open.set(file, stack);
    } else if (event.type === 'test:stderr') {
      say({noise: file, err: String(data.message).slice(-3000)});
    } else if (event.type === 'test:summary') {
      if (!data.file) say({end: 'node'});
    } else if (event.type === 'test:pass' || event.type === 'test:fail') {
      if (data.details && data.details.type === 'suite') continue;
      const error = data.details && data.details.error;
      const text = error ? String((error.cause && error.cause.stack) || error.cause || error.message) : '';
      if (data.file && data.name && data.file.endsWith(data.name) && data.nesting === 0) {
        if (event.type === 'test:fail') say({load: file, err: text});
        continue;
      }
      const stack = (open.get(file) || []).slice(0, data.nesting);
      const status = data.skip !== undefined || data.todo !== undefined ? 'skip'
        : event.type === 'test:pass' ? 'pass' : 'fail';
      say({file, path: stack, name: data.name, status, err: text.slice(-3000)});
    }
  }
}
'''


def write_shims(folder):
    """Write the reporters into a folder; return the folder."""
    os.makedirs(folder, exist_ok=True)
    for name, text in (("sitecustomize.py", SHIM), ("lean_pytest_report.py", PYTEST), ("lean_node.mjs", NODE)):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    lean_facts_runners.write(folder)
    return folder
