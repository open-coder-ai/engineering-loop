"""What jest, vitest, mocha, minitest, rspec and phpunit ran, whatever started them: how they are told to say it."""
import glob
import json
import os
import re
import shutil
import xml.etree.ElementTree as xml

import lean_facts_printed as printed
import lean_facts_report as report
from lean_facts_tree import is_side

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean_shims")
LARGEST = 64 * 1024 * 1024  # of one results file: more is not read
DATA_SET = re.compile(r" with data set (?:#(\d+)|\"(.*)\")$", re.S)
PLACE = re.compile(r"(?<![^\s:'\"()<>|])(?:file://)?((?:[A-Za-z]:)?[^\s:'\"()<>|]+\.(?:[cm]?[jt]sx?|rb|php))\b")
WANTED = re.compile(r"(?<![\w-])(pytest|unittest|jest|vitest)(?![\w-])|node\s+--test|\bgo test\b|\bcargo test\b")
STOPS = re.compile(r"(?<![\w-])(?:--bail|-failfast|--failfast|--fail-fast)(?![\w-])")  # runners with no reporter
CARGO_STOPS = "error: test failed, to rerun pass"  # cargo leaves the targets after a red one, unless told not to
CARGO_WENT_ON = re.compile(r"(?m)^error: \d+ targets? failed")
RUBY_DIED = re.compile(r"(?m)^\S+\.rb:\d+:in .*\(\w*(?:Error|Exception)\)")  # before minitest or rspec was there


def write(folder):
    """Write what node, ruby and php load first into the reporters' folder."""
    for name in ("lean_js.cjs", "lean_ruby.rb", "lean_php.php"):
        shutil.copyfile(os.path.join(HERE, name), os.path.join(folder, name))
    os.makedirs(os.path.join(folder, "php"), exist_ok=True)
    with open(os.path.join(folder, "php", "lean.ini"), "w", encoding="utf-8") as handle:
        handle.write(f'auto_prepend_file = "{at(folder, "lean_php.php")}"\n')


def at(folder, name):
    """Return a file of the reporters' folder as every runtime reads it."""
    return os.path.join(folder, name).replace("\\", "/")


def switched_on(env, folder):
    """Return the environment's values that make node, ruby and php load the reporters; what was set stays."""
    found = {"NODE_OPTIONS": f'--require "{at(folder, "lean_js.cjs")}"',
             "PHP_INI_SCAN_DIR": os.pathsep.join([env.get("PHP_INI_SCAN_DIR", ""), at(folder, "php")])}
    if not re.search(r"\s", folder):  # ruby splits its options at every blank
        found["RUBYOPT"] = f'-r{at(folder, "lean_ruby.rb")}'
    return {name: value if name.startswith("PHP") else " ".join(filter(None, [env.get(name), value]))
            for name, value in found.items()}


def junit(path, tree):
    """Read phpunit's results: (tests, load errors), or None when they cannot be read."""
    tests = []
    try:
        if os.path.getsize(path) > LARGEST:
            return None
        for case in xml.parse(path).iter("testcase"):
            wrong = next((each for each in case if each.tag in ("failure", "error")), None)
            skipped = case.find("skipped") is not None
            name = DATA_SET.sub(lambda found: f"[{found[1] or found[2]}]", case.get("name", ""))
            tests.append(report.row(report.forward(case.get("file", ""), tree),
                                    list(filter(None, [case.get("class", "").rsplit("\\", 1)[-1]])), name,
                                    "fail" if wrong is not None else "skip" if skipped else "pass",
                                    (wrong.text or "")[-3000:] if wrong is not None else ""))
    except (OSError, xml.ParseError, ValueError):
        return None
    return tests, {}


def claims(path):
    """Return (the runners that said they were there, those of them that began to run tests)."""
    found = {"claim": set(), "start": set()}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith(('{"claim"', '{"start"')):
                    [(what, runner)] = json.loads(line).items()
                    found[what].add(runner)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return found["claim"], found["start"]


def gathered(report_file, tree):
    """Return what the runners wrote to files of their own: [(tests, load errors), ...]."""
    found = [report.jest_json(path, tree) for path in sorted(glob.glob(glob.escape(report_file) + ".*.json"))]
    found += [junit(path, tree) for path in sorted(glob.glob(glob.escape(report_file) + ".*.xml"))]
    return [one for one in found if one is not None]


def not_loaded(out, tree, claimed):
    """Return {test file, "" when it is not said: what was printed} for a runner that ended before its first test,
    `claimed`: the runners that were there and began none; else {}."""
    if not claimed & {"mocha", "minitest", "rspec", "phpunit"} and not RUBY_DIED.search(out):
        return {}
    for found in PLACE.finditer(out):
        path = report.forward(found.group(1).removeprefix("./"), tree)
        if is_side(path) and os.path.isfile(os.path.join(tree, path)):
            return {path: out[-3000:]}
    return {"": out[-3000:]}


def read_results(run, text, tree, report_file, json_file):
    """Fill run with the tests its runners reported, whatever started them.

    "read" says single tests are named; "tally" is what was printed when none is. `text`: the command with what it
    stands for; `json_file`: where jest's and vitest's own flags put their results."""
    tests, loads, whole = report.reported(report_file, tree)
    found = list(filter(None, [report.jest_json(json_file, tree)])) + gathered(report_file, tree)
    cut = report.cut(report_file)
    if not (tests or loads or found) or re.search(r"\bgo\b", text):
        *more, seen = report.go_json(run["out"], report.modules(tree))
        found += [more] if seen else []
    if "\ntest result: " in run["out"] or re.search(r"\bcargo\b", text):
        *more, seen = report.cargo_text(run["out"])
        found += [more] if seen else []
        cut = cut or CARGO_STOPS in run["out"] and not CARGO_WENT_ON.search(run["out"])
    for rows, errors in found:
        tests, loads = tests + rows, {**loads, **errors}
    (claimed, began), named = claims(report_file), bool(tests or loads or found)
    if not named and (died := not_loaded(run["out"], tree, claimed - began)):
        loads, named, run["died"] = died, True, True
    cut = cut or bool(STOPS.search(text)) and any(one["status"] == "fail" for one in tests)
    tally = None if named else printed.tally(run["out"])
    run.update(tests=tests, loads=loads, read=named, whole=whole, cut=cut, tally=tally,
               expected=not tally and bool(claimed or WANTED.search(text)))
