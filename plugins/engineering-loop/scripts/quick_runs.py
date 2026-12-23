"""The quick path's runs of the settings file's test and lint commands, each only if the gate's judgement passes it."""
import os
import re
import subprocess
import time

import loop_gate_hook
import quick_context as context
from onboard_rules import settings_commands
import suite_clone
from check_sizing import is_test
from collect_run_summary_red import test_name
from gate_base import git, secret_paths
from loop_md import clean_text, read_text, section, table_rows

SECONDS = 570  # for all commands of one call: under the longest limit a shell tool gives (600 s)
TESTS = ("Unit tests", "Integration tests", "End-to-end tests")
LINT = ("Lint / format / type check",)
WIDTH = 400  # a runner's line is cut here before anything reads it
UNITTEST = re.compile(r"(?:FAIL|ERROR): (\S+) \(([\w.]+)\)")
RAISED = re.compile(r"[A-Za-z_][\w.]*(?::|$)")
CITED = re.compile(r"([\w./-]{1,200}):\s{0,3}(\w{1,200})(?:-\d{1,9})?")


def one(command, cwd, seconds):
    """Run one command; return (exit code, its output), or (None, why it could not run)."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        refused = loop_gate_hook.judged(command, cwd)
        if refused:
            return None, refused
        done = context.process(suite_clone.command_argv(command, env), cwd, seconds, "", env)
    except subprocess.TimeoutExpired:
        return None, f"did not finish in {int(seconds)} s"
    except Exception as error:  # noqa: BLE001 - what cannot be judged or started is said, never passed
        return None, f"{type(error).__name__}: {error}"
    out = done.stdout + done.stderr
    return (None, f"not found or not runnable: {end(out)}") if done.returncode in (126, 127) else (done.returncode, out)


def run(ctx, cwd, labels):
    """Run the commands of these lines; return [(command, exit code or None, output)], each printed as it ended."""
    ends, results = time.monotonic() + SECONDS, []
    for command in settings_commands(ctx.settings, labels):
        code, out = one(command, cwd, max(ends - time.monotonic(), 1))
        results.append((command, code, out))
        print(f"ran `{command}`: " + (f"COULD NOT RUN: {clean_text(out[:600])}" if code is None else
                                      f"exit {code} · {end(out, 3, 120, ' · ')}"))
    return results


def end(out, count=25, width=WIDTH, joint="\n"):
    """Return the end of an output, for a person or an agent to read."""
    return joint.join([clean_text(line.strip()[:width]) for line in out.splitlines() if line.strip()][-count:])


def failures(out):
    """Return {test id: its failing line} from unittest or pytest output; other runners give none."""
    found, current, raised = {}, None, False
    for line in (row[:WIDTH] for row in out.splitlines()):
        header = UNITTEST.match(line)
        if header:
            name, inside = header.groups()
            current, raised = inside if inside.endswith("." + name) else f"{inside}.{name}", False
            found[current] = line
        elif line.startswith(("FAILED ", "ERROR ")) and "::" in line:
            found[line.split(" ", 1)[1].split(" - ")[0].strip()] = line
        elif line.startswith(("=====", "Ran ")):
            current = None
        elif current and line.startswith("  "):
            raised = True  # a traceback frame: the next line that names an error is the one raised
        elif current and raised and RAISED.match(line):
            found[current], raised = f"{found[current].split(' :: ')[0]} :: {line}"[:WIDTH], False
    return {label: line.replace(" :: ", " ") for label, line in found.items()}


def line_for(test, found):
    """Return the one failing line of the named test, or None when the output shows none, or more than one test."""
    stem = os.path.splitext(os.path.basename(test.split("::")[0]))[0] if "::" in test else ""
    lines = [line for label, line in found.items() if test_name(label.split("[")[0]) == test_name(test)
             and (not stem or stem in re.split(r"[./:\\\[]", label))]
    return lines[0] if len(lines) == 1 or lines and "[" in lines[0] else None


def judge_runs(results, baseline):
    """Return (whether every command ran, the newly red ones), against baseline.md."""
    red, seen = [], {row.strip() for row in (read_text(baseline).splitlines() if os.path.exists(baseline) else [])}
    for command, code, out in results:
        if not code:
            continue
        found = failures(out)
        new = [line for line in found.values() if line.strip() not in seen]
        if new or not found and not any(row.startswith(f"`{command}` exit ") for row in seen):
            red.append(f"`{command}` is red:\n" + ("\n".join(new) or end(out)))
        else:
            fresh = [line for line in end(out, 200).splitlines() if "FAIL" in line and line not in seen]
            print(f"`{command}` was red before the task too: a new failure in it is the task's. FAIL lines not in "
                  "baseline.md, then its end:", *fresh, end(out), sep="\n")
    return bool(results) and all(code is not None for _, code, _ in results), red


def baseline_text(results):
    """Return baseline.md from the runs on the code before the change."""
    rows = [row for command, code, out in results if code
            for row in (f"`{command}` exit {code}", *(failures(out).values() or [end(out, 200)]))]
    return "\n".join(rows or ["none"]) + "\n"


def cited(root, verify_path):
    """Return the lines verify.md cites in its Tests and Code columns, read from the checkout's tracked files only."""
    names = git(root, "ls-files", "-z").split("\0")
    held = set(names) - set(secret_paths(names)) - {""}  # ls-files -z ends with an empty name: no file
    out, missed = [], []
    rows = table_rows(section(read_text(verify_path), "Every requirement"))
    for part in (part.strip() for cells in rows if len(cells) > 6
                 for part in re.split(r"[,;]", f"{cells[2]},{cells[4]}".replace("`", "").replace("\\", "/"))):
        found = CITED.fullmatch(part)
        name, at = found.groups() if found else ("", "")
        lines = read_text(os.path.join(root, name)).splitlines() if name in held \
            and not os.path.islink(os.path.join(root, name)) else []
        spot = int(at) - 1 if at.isdigit() else next((i for i, line in enumerate(lines) if at and at in line), -1)
        if 0 <= spot < len(lines) and len(out) < 80:
            first = max(spot - 3, 0) if at.isdigit() else spot
            out += [f"--- {name}:{first + 1}", *(clean_text(line[:200]) for line in lines[first:spot + 6])]
        elif part.strip("-"):
            missed.append(part)
    if missed:
        out.append("Open these yourself: " + clean_text("; ".join(dict.fromkeys(missed))))
    return "\n".join(out)


TEST_DEF = re.compile(r"(?m)^\s*(?:async\s+)?def\s+(test\w*)\s*\(")


def new_tests(ctx):
    """Return `file::name` of each Python test the changed, declared test files hold and the base did not."""
    found = []
    for name in context.pending(ctx):
        path = os.path.join(ctx.repo, name)
        if is_test(name) and os.path.isfile(path):
            before = git(ctx.repo, "show", f"{ctx.base}:{name}", check=False) or ""
            had = set(TEST_DEF.findall(before))
            found += [f"{name}::{test}" for test in dict.fromkeys(TEST_DEF.findall(read_text(path))) if test not in had]
    return found
