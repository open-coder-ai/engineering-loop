"""Run the settings file's test and lint commands under a time limit that ends their whole process tree."""
import json
import os
import pathlib
import re
import secrets
import shlex
import signal
import subprocess
import tempfile
import threading
import time

import lean_facts_report as report
import loop_gate_hook
import loop_run_ended
import suite_clone
from loop_md import clean_text, read_text

LIMIT = 900  # seconds for one whole command when the settings file names none
NAMED = 300  # seconds for one run of the tests the points name, alone
ALL = 2400  # seconds for all commands of one call
LIMIT_LINE = re.compile(r"(?m)^-[ \t]*Command time limit:[ \t]*`?(\d{1,5})")
MARK = "LEAN_RUN_MARK"
JUDGING = threading.Lock()  # the gate's judgement keeps state of its own: one command at a time
OUTSIDE = "the tests used the project's installed code, not this copy"
MAX_OUTPUT = 40 * 1024 * 1024
NONE_RAN = re.compile(r"(?i)\bno tests? (?:ran|found|were found|to run|files? found)\b|\bran 0 tests\b|"
                      r"\bcollected 0 items\b|\b0 passing\b|\[no test files\]")
STOPS = re.compile(r"(?<![\w-])(?:--bail|-failfast|--failfast|--fail-fast)(?![\w-])")  # runners with no reporter
FAILED = re.compile(r"(?m)\b[1-9]\d* (?:failed|failing|failures?)\b|^(?:FAIL|FAILED|not ok)\b")


class Budget:
    """The time left for one `take`, and what each command may use of it."""

    def __init__(self, settings, clock=time.monotonic):
        found = LIMIT_LINE.search(read_text(settings)) if os.path.isfile(settings) else None
        self.clock, self.each = clock, int(found.group(1)) if found else LIMIT
        self.ends = clock() + ALL

    def seconds(self, named=False):
        """Return the seconds the next command may take; 0 when the time is used up."""
        limit = min(NAMED, self.each) if named else self.each
        return max(min(limit, self.ends - self.clock()), 0)


def kill_marked(mark):
    """End every process that carries this run's mark: what left the process group. Linux only."""
    wanted = f"{MARK}={mark}".encode()
    for entry in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open(f"/proc/{entry}/environ", "rb") as handle:
                if wanted in handle.read().split(b"\0"):
                    os.kill(int(entry), signal.SIGKILL)
        except (OSError, ValueError):
            continue


def process(argv, cwd, env, seconds):
    """Run argv with no input, its output to a file; return (exit code or None when the time ran out, output)."""
    held, mark = loop_run_ended.job(), secrets.token_hex(12)
    env = {**env, MARK: mark}
    flags = {"creationflags": held.flags | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {
        "start_new_session": True}
    with tempfile.TemporaryFile() as out:
        started = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                   stderr=subprocess.STDOUT, **flags)
        code, ends = None, time.monotonic() + seconds
        try:
            held.adopt(started)
            while code is None and time.monotonic() < ends and os.fstat(out.fileno()).st_size <= MAX_OUTPUT:
                try:
                    code = started.wait(timeout=min(0.5, max(ends - time.monotonic(), 0.01)))
                except subprocess.TimeoutExpired:
                    continue
        finally:
            held.end()
            if os.name != "nt":
                try:
                    os.killpg(started.pid, signal.SIGKILL)
                except OSError:
                    pass
                kill_marked(mark)
            elif code is None:
                subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe"),
                                "/F", "/T", "/PID", str(started.pid)], capture_output=True, timeout=30, check=False)
            started.kill()
            try:
                started.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            held.close()
        out.seek(0)
        return code, out.read(MAX_OUTPUT).decode("utf-8", errors="replace")


def environment(tree, shims, report_file, origin):
    """Return the environment of a command in a clean copy, with the reporters switched on."""
    env = suite_clone.environment(tree=tree)
    paths = [shims, env.get("PYTHONPATH", "")]
    env.update({"LEAN_REPORT": report_file, "LEAN_TREE": tree,
                "LEAN_ORIGIN": os.path.realpath(origin), "LEAN_OUTSIDE": report_file + ".outside",
                "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0",
                "CARGO_TERM_COLOR": "never", "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": os.pathsep.join(filter(None, paths)),
                "PYTEST_ADDOPTS": " ".join(filter(None, [env.get("PYTEST_ADDOPTS"), "-p lean_pytest_report",
                                                          "-p no:cacheprovider --continue-on-collection-errors"])),
                "GOFLAGS": " ".join(filter(None, [env.get("GOFLAGS"), "-json", "-count=1"]))})
    return env


def recipe(command, tree):
    """Return the command with what it stands for: package.json's script, or a Makefile."""
    words, text = command.split(), command
    if words[:1] and words[0] in ("npm", "yarn", "pnpm"):
        name = next((word for word in words[1:] if word not in ("run", "--silent", "-s")), "test")
        try:
            with open(os.path.join(tree, "package.json"), encoding="utf-8") as handle:
                text += " " + str(json.load(handle)["scripts"][name])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if words[:1] == ["make"] and os.path.isfile(os.path.join(tree, "Makefile")):
        text += "\n" + read_text(os.path.join(tree, "Makefile"))
    return text


def extended(command, text, json_file):
    """Return the command with the flags that make jest, vitest and cargo say everything."""
    words = command.split()
    js = re.search(r"(?<![\w-])(jest|vitest)(?![\w-])", text)
    node = words[:1] and words[0] in ("npm", "yarn", "pnpm", "npx", "jest", "vitest")
    if js and node:
        into = f"--outputFile={shlex.quote(json_file)}"
        flags = f"--json {into}" if js.group(1) == "jest" else f"--reporter=default --reporter=json {into}"
        joint = " -- " if words[0] == "npm" and "--" not in words else " "
        return command + joint + flags
    if words[:2] == ["cargo", "test"] and "--no-fail-fast" not in words:
        return " ".join(["cargo", "test", "--no-fail-fast", *words[2:]])
    return command


def module_name(tree):
    """Return go.mod's module name, or ""."""
    path = os.path.join(tree, "go.mod")
    found = re.search(r"(?m)^module\s+(\S+)", read_text(path)) if os.path.isfile(path) else None
    return found.group(1) if found else ""


def read_results(run, text, tree, report_file, json_file):
    """Fill run with the tests the command's runner reported; "read" says single tests are named."""
    tests, loads, whole = report.reported(report_file, tree)
    found = report.jest_json(json_file, tree)
    if found:
        tests, loads = tests + found[0], {**loads, **found[1]}
    named = bool(tests or loads or found)
    if not named and re.search(r"\bgo\b", text):
        tests, loads, named = report.go_json(run["out"], module_name(tree))
    if not named and re.search(r"\bcargo\b", text):
        tests, loads, named = report.cargo_text(run["out"])
    wanted = re.search(r"(?<![\w-])(pytest|unittest|jest|vitest)(?![\w-])|node\s+--test|\bgo test\b|\bcargo test\b",
                       text)
    stopped = report.cut(report_file) or bool(STOPS.search(text)) and any(one["status"] == "fail" for one in tests)
    run.update(tests=tests, loads=loads, read=named, whole=whole, expected=bool(wanted), cut=stopped)


def judge(run, code):
    """Set the run's end and why, from the report first and the exit code second."""
    tests = run["tests"]
    failed = [one for one in tests if one["status"] == "fail"]
    ran = [one for one in tests if one["status"] != "skip"]
    if code is None and len(run["out"]) >= MAX_OUTPUT // 2:
        run.update(end="fail", ran=False, why="the tests printed more than can be read and were ended")
    elif code is None:
        run.update(end="time", why=f"the tests did not end in {run['limit']:g} s")
    elif code in (126, 127) and not ran:
        run.update(end="fail", ran=False, why="the command was not found or could not run")
    elif failed or run["loads"]:
        run.update(end="fail", why=f"{len(failed)} failed, {len(run['loads'])} not loaded")
    elif not run["whole"]:
        run.update(end="fail", ran=False, why="the run ended before its runner finished")
    elif run["read"] and not ran:
        run.update(end="fail", ran=False, why="no tests ran")
    elif not run["read"] and NONE_RAN.search(run["out"]):
        run.update(end="fail", ran=False, why="no tests ran", empty=code == 0)
    elif run["expected"] and not run["read"]:
        run.update(end="fail", ran=False, why=f"the runner reported no result (exit {code})")
    elif code:
        run.update(end="fail", why=f"exit {code} though no test is reported failed")
    elif not run["read"] and FAILED.search(run["out"]):
        run.update(end="fail", ran=False, why="exit 0 but the output reports failures: cannot tell")
    else:
        run.update(end="pass", why="")


def run(command, tree, shims, budget, tests=True, named=False, origin=""):
    """Run one approved command in a clean copy; return what happened. `ran` False: it says nothing of the tests."""
    seconds = budget.seconds(named)
    result = {"line": command, "seconds": 0, "end": "time", "why": "the time for all commands was used up",
              "limit": seconds, "out": "", "tests": [], "loads": {}, "read": False, "whole": True, "ran": True,
              "expected": False}
    if not seconds:
        result["ran"] = False
        return result
    with tempfile.TemporaryDirectory(prefix="lean-report-") as folder:
        report_file = os.path.join(folder, "report.jsonl").replace("\\", "/")
        json_file = os.path.join(folder, "report.json").replace("\\", "/")
        env = environment(tree, shims, report_file, origin or tree)
        text = recipe(command, tree)
        if "--test-reporter" not in text:
            url = pathlib.Path(shims, "lean_node.mjs").as_uri()
            env["NODE_OPTIONS"] = " ".join(filter(None, [env.get("NODE_OPTIONS"), f"--test-reporter={url}",
                                                          "--test-reporter-destination=stdout"]))
        started = time.monotonic()
        try:
            with JUDGING:
                refused = loop_gate_hook.judged(command, origin or tree)  # as typed in the repository
            if refused:
                result.update(end="fail", ran=False, why=refused)
                return result
            argv = suite_clone.command_argv(extended(command, text, json_file) if tests else command, env)
            code, result["out"] = process(argv, tree, env, seconds)
        except Exception as error:  # noqa: BLE001 - what cannot be judged or started is said, never passed
            result.update(end="fail", ran=False, why=clean_text(f"{type(error).__name__}: {error}"))
            return result
        result["seconds"] = round(time.monotonic() - started, 1)
        if os.path.exists(report_file + ".outside"):
            result.update(end="fail", ran=False, why=OUTSIDE, outside=True)
        elif tests:
            read_results(result, text, tree, report_file, json_file)
            judge(result, code)
        elif code is None:
            result.update(end="time", why=f"did not end in {seconds:g} s")
        else:
            result.update(end="fail" if code else "pass", ran=code not in (126, 127),
                          why=f"exit {code}" if code else "")
            if code in (126, 127):
                result["why"] += ": the command was not found or could not run"
    return result
