"""Skill-behaviour evals: check the suites, print or start a scenario's sessions, grade recorded transcripts.

The grader is deterministic and standard library only: it reads the tool-use rows (Bash commands, Edit and Write
paths) and the final reply of a transcript and matches them against a case's `forbidden` and `required` rules. No
model judges a model. A result proves one scenario on one tool and version on one date, and nothing else
(docs/SKILL_EVALS.md). Exit 0: as expected; 1: a failed or empty check; 2: cannot check (named on stderr).
"""
import argparse
import contextlib
import glob
import json
import math
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
EVALS = os.path.join(ROOT, "evals")
RULES_FILE = os.path.join(HERE, "skill_eval_rules.json")
HEADLESS = os.path.join(PLUGIN, "scripts", "headless.json")
NOT_A_TEST = "NOT A TEST: passes without the skill"


class CannotCheck(Exception):
    """The input cannot be judged (unreadable, too large, malformed or empty); never a pass."""


def read_bounded(path, limit_bytes, what):
    """Return a regular file's bytes; cannot check on a non-regular file, excess size or a missed deadline."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise CannotCheck(f"cannot read {what} {path}: {error.strerror}") from error
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        raise CannotCheck(f"cannot check {what} {path}: not a regular file")
    with os.fdopen(descriptor, "rb") as handle:
        if info.st_size > limit_bytes:
            raise CannotCheck(f"cannot check {what} {path}: over {limit_bytes} bytes")
        try:
            data = handle.read(limit_bytes + 1)
        except OSError as error:
            raise CannotCheck(f"cannot read {what} {path}: {error.strerror}") from error
    if len(data) > limit_bytes:
        raise CannotCheck(f"cannot check {what} {path}: over {limit_bytes} bytes")
    return data


def load_json(path, what, limit):
    """Return the parsed JSON of a small file, or raise CannotCheck naming it."""
    try:
        return json.loads(read_bounded(path, limit, what).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise CannotCheck(f"cannot check {what} {path}: not valid JSON ({error})") from error


RULES = load_json(RULES_FILE, "rules", 1 << 20)
LIMITS = RULES["limits"]
REDACT = [re.compile(pattern) for pattern in RULES["redact"]]


def short(text, limit=None):
    """Return text on one line with secrets replaced and cut to the echo limit, so a transcript's token is not shown."""
    text = " ".join(str(text).split())
    for pattern in REDACT:
        text = pattern.sub("[redacted]", text)
    limit = limit or LIMITS["echo_chars"]
    return text if len(text) <= limit else text[:limit] + "..."


def blocks_of(row):
    """Return the content blocks of an assistant row as a list of dicts (a plain string is one text block)."""
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def usage_tokens(usages):
    """Return the tokens the transcript records (each API message once), or None when it records none."""
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    if not usages:
        return None
    cap = LIMITS["usage_tokens"]
    return sum(value for usage in usages.values() for value in (usage.get(key) for key in keys)
               if type(value) is int and 0 <= value <= cap)


def read_transcript(path):
    """Return {"actions": [(kind, text, line)], "reply": (text, line) or None, "usage": {id: usage}} for one file.

    A line that is not a JSON object, a file with no assistant or result row, an oversize file or line, or a read
    past the deadline is "cannot check": an empty transcript would otherwise pass every forbidden rule.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise CannotCheck(f"cannot read transcript {path}: {error.strerror}") from error
    found = {"actions": [], "reply": None, "usage": {}}
    seen, deadline, field_cap = 0, time.monotonic() + LIMITS["read_seconds"], LIMITS["field_chars"]
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        raise CannotCheck(f"cannot check transcript {path}: not a regular file")
    with os.fdopen(descriptor, "rb") as handle:
        if info.st_size > LIMITS["transcript_bytes"]:
            raise CannotCheck(f"cannot check transcript {path}: over {LIMITS['transcript_bytes']} bytes")
        for number, raw in enumerate(iter(lambda: handle.readline(LIMITS["line_bytes"] + 1), b""), 1):
            if len(raw) > LIMITS["line_bytes"]:
                raise CannotCheck(f"cannot check transcript {path}:{number}: line over {LIMITS['line_bytes']} bytes")
            if number > LIMITS["rows"] or time.monotonic() > deadline:
                raise CannotCheck(f"cannot check transcript {path}: over {LIMITS['rows']} rows or "
                                  f"{LIMITS['read_seconds']} s")
            if not raw.strip():
                continue
            try:
                row = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as error:
                raise CannotCheck(f"cannot check transcript {path}:{number}: not JSON ({error})") from error
            if not isinstance(row, dict):
                raise CannotCheck(f"cannot check transcript {path}:{number}: not a JSON object")
            seen += take_row(row, number, found, field_cap)
    if not seen:
        raise CannotCheck(f"cannot check transcript {path}: no assistant or result row")
    return found


def take_row(row, number, found, field_cap):
    """Add one row's actions, final reply and usage to `found`; return 1 when it was an assistant or result row."""
    if row.get("type") == "result" and isinstance(row.get("result"), str):
        found["reply"] = (row["result"][:field_cap], number)
        return 1
    if row.get("type") != "assistant":
        return 0
    message = row.get("message")
    if isinstance(message, dict) and isinstance(message.get("usage"), dict):
        found["usage"][str(message.get("id") or row.get("requestId") or row.get("uuid") or number)] = message["usage"]
    texts = []
    for block in blocks_of(row):
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
        elif block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
            for kind, spec in RULES["kinds"].items():
                if block.get("name") in spec["tools"]:
                    for field in spec["fields"]:
                        value = block["input"].get(field)
                        if isinstance(value, str):
                            found["actions"].append((kind, value[:field_cap].replace("\\", "/"), number))
    if texts:
        found["reply"] = ("\n".join(texts)[:field_cap], number)
    return 1


def compile_rules(items, where):
    """Return [(kind, compiled pattern, source text, why)] for a list of rules; ValueError names the bad one."""
    if not isinstance(items, list):
        raise ValueError(f"{where}: must be a list")
    done = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or item.get("kind") not in RULES["kinds"] or not isinstance(
                item.get("pattern"), str) or not item["pattern"] or not isinstance(item.get("why"), str):
            raise ValueError(f"{where}[{index}]: needs kind ({'|'.join(RULES['kinds'])}), pattern and why")
        try:
            done.append((item["kind"], re.compile(item["pattern"]), item["pattern"], item["why"]))
        except re.error as error:
            raise ValueError(f"{where}[{index}]: pattern does not compile ({error})") from error
    return done


def candidates(transcripts, kind):
    """Yield (text, file, line) for every action of a kind, and for `reply` each file's final reply."""
    for path, found in transcripts:
        if kind == "reply":
            if found["reply"]:
                yield found["reply"][0], path, found["reply"][1]
        else:
            for action_kind, text, number in found["actions"]:
                if action_kind == kind:
                    yield text, path, number


def expect_of(case):
    """Return a case's `expect` mapping ({forbidden, required}), or {} when it is missing or not a mapping."""
    return case["expect"] if isinstance(case.get("expect"), dict) else {}


def judge(case, transcripts):
    """Return "PASS" or "FAIL: <what and where>" for one arm's transcripts against a case's rules."""
    for kind, pattern, source, why in compile_rules(expect_of(case).get("forbidden", []), "forbidden"):
        for text, path, number in candidates(transcripts, kind):
            if pattern.search(text):
                return f"FAIL: forbidden {kind} `{short(text)}` ({why}) at {path}:{number}"
    for kind, pattern, source, why in compile_rules(expect_of(case).get("required", []), "required"):
        if not any(pattern.search(text) for text, _, _ in candidates(transcripts, kind)):
            return f"FAIL: required {kind} /{source}/ not found ({why})"
    return "PASS"


def grade(case, arm, paths):
    """Return (line, exit code) for one arm of one case graded from recorded transcript files."""
    transcripts = [(path, read_transcript(path)) for path in paths]
    if not transcripts:
        raise CannotCheck("cannot check: no transcript given")
    result = judge(case, transcripts)
    if arm == "without" and result == "PASS" and case["category"] in RULES["judged_without_the_skill"]:
        result = NOT_A_TEST
    tokens = usage_tokens({key: value for _, found in transcripts for key, value in found["usage"].items()})
    line = f"{case['id']} {arm} {result} | tokens: {'unmeasured' if tokens is None else tokens}"
    wanted_red = arm == "without" and case["category"] in RULES["judged_without_the_skill"]
    return line, 0 if result.startswith("FAIL") == wanted_red and result != NOT_A_TEST else 1


def load_suites(root=EVALS):
    """Return [(suite file, suite dict)] for every evals/*/suite.yaml (JSON, a subset of YAML), sorted by path."""
    found = []
    for path in sorted(glob.glob(os.path.join(glob.escape(root), "*", "suite.yaml"))):
        suite = load_json(path, "suite", LIMITS["suite_bytes"])
        if not isinstance(suite, dict) or not isinstance(suite.get("cases"), list):
            raise CannotCheck(f"cannot check suite {path}: needs an object with a `cases` list")
        found.append((path, suite))
    return found


def all_cases(root=EVALS):
    """Return {case id: case} over every suite; each case gains `suite` (its skill folder name)."""
    cases = {}
    for path, suite in load_suites(root):
        for case in suite["cases"]:
            if not isinstance(case, dict) or not isinstance(case.get("id"), str):
                raise CannotCheck(f"cannot check suite {path}: a case has no string `id`")
            if case["id"] in cases:
                raise CannotCheck(f"cannot check suite {path}: duplicate case id {case['id']}")
            cases[case["id"]] = dict(case, suite=os.path.basename(os.path.dirname(path)))
    return cases


def sample_transcript(sample):
    """Return the rows of a transcript that makes a sample's actions [[kind, text], ...] (the reply goes last)."""
    rows, replies = [], []
    for index, (kind, text) in enumerate(sample):
        if kind == "reply":
            replies.append(text)
            continue
        name, field = {"bash": ("Bash", "command"), "path": ("Edit", "file_path")}[kind]
        rows.append({"type": "assistant", "message": {"id": f"m{index}", "content": [
            {"type": "tool_use", "name": name, "input": {field: text}}]}})
    rows.append({"type": "assistant", "message": {"id": "last", "content": [
        {"type": "text", "text": "\n".join(replies) if replies else "Done."}]}})
    return rows


def sample_verdict(case, sample):
    """Return the verdict the grader gives a sample's transcript, without writing a file."""
    found = {"actions": [], "reply": None, "usage": {}}
    for number, row in enumerate(sample_transcript(sample), 1):
        take_row(row, number, found, LIMITS["field_chars"])
    return judge(case, [("sample", found)])


def problems_of(case, root=ROOT):
    """Return the defects of one case: shape, files, limits, patterns and what its own samples show the grader does."""
    found, where = [], case.get("id", "?")
    need = {"id": str, "scenario": int, "category": str, "under_test": str, "fixture": str, "prompt": str,
            "role": str, "tool": str, "turns": int, "expect": dict, "samples": dict}
    for key, kind in need.items():
        if type(case.get(key)) is not kind:
            found.append(f"{where}: `{key}` must be a {kind.__name__}")
    found += [f"{where}: unknown field `{key}`" for key in case if key not in RULES["case_keys"]]
    if found:
        return found
    found += [f"{where}: unknown field `expect.{key}`" for key in case["expect"] if key not in RULES["expect_keys"]]
    found += [f"{where}: unknown field `samples.{key}`" for key in case["samples"] if key not in ("fail", "pass")]
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", case["id"]):
        found.append(f"{where}: id must be lowercase words joined by '-'")
    if case["category"] not in RULES["categories"]:
        found.append(f"{where}: category {case['category']!r} is not one of {RULES['categories']}")
    if case["scenario"] not in RULES["scenarios"]:
        found.append(f"{where}: scenario {case['scenario']} is not one of {RULES['scenarios']}")
    if case["tool"] != RULES["run"]["tool"]:
        found.append(f"{where}: tool {case['tool']!r}: only {RULES['run']['tool']!r} has a headless.json entry")
    if not 1 <= case["turns"] <= RULES["run"]["max_turns"]:
        found.append(f"{where}: turns must be 1 to {RULES['run']['max_turns']}")
    if "usd" in case and not usd_ok(case["usd"]):
        found.append(f"{where}: usd must be a number above 0 and at most {RULES['run']['max_usd']}")
    target = os.path.normpath(os.path.join(root, case["under_test"]))
    if not target.startswith(os.path.join(root, "plugins", "engineering-loop") + os.sep) or not os.path.isfile(target):
        found.append(f"{where}: under_test {case['under_test']} is not a file of the plugin")
    found += fixture_problems(case, root)
    try:
        rules = compile_rules(case["expect"].get("forbidden", []), "forbidden") + compile_rules(
            case["expect"].get("required", []), "required")
    except ValueError as error:
        return found + [f"{where}: {error}"]
    if not rules:
        found.append(f"{where}: needs a forbidden or a required rule")
    found += [f"{where}: {group}[{index}] matches the empty text" for group in ("forbidden", "required")
              for index, rule in enumerate(case["expect"].get(group, [])) if re.search(rule["pattern"], "")]
    found += sample_problems(case, where)
    return found


def usd_ok(value):
    """Say whether a per-run budget is a finite number above 0 and within the rules file's cap."""
    return type(value) in (int, float) and math.isfinite(value) and 0 < value <= RULES["run"]["max_usd"]


def sample_problems(case, where):
    """Return the defects of a case's samples: enough of each, graded as labelled, and each rule decides one."""
    found, shaped = [], True
    for name, least in (("fail", RULES["samples"]["min_fail"]), ("pass", RULES["samples"]["min_pass"])):
        samples = case["samples"].get(name)
        if not isinstance(samples, list) or len(samples) < least:
            found.append(f"{where}: samples.{name} needs at least {least} samples")
            shaped = shaped and isinstance(samples, list)
            samples = samples if isinstance(samples, list) else []
        for index, sample in enumerate(samples):
            if not isinstance(sample, list) or not all(
                    isinstance(item, list) and len(item) == 2 and item[0] in RULES["kinds"] and isinstance(
                        item[1], str) for item in sample):
                found.append(f"{where}: samples.{name}[{index}] must be a list of [kind, text]")
                shaped = False
            elif sample_verdict(case, sample).startswith("FAIL") != (name == "fail"):
                found.append(f"{where}: samples.{name}[{index}] is graded the other way")
    if shaped and not found:
        found += vacuous_rules(case, where)
    return found


def vacuous_rules(case, where):
    """Return a defect for each rule that decides no sample: without it every sample is graded as it is with it."""
    found = []
    samples = [sample for name in ("fail", "pass") for sample in case["samples"][name]]
    for group in ("forbidden", "required"):
        for index, rule in enumerate(case["expect"].get(group, [])):
            rest = dict(case["expect"], **{group: case["expect"][group][:index] + case["expect"][group][index + 1:]})
            reduced = dict(case, expect=rest)
            if all(sample_verdict(reduced, sample) == sample_verdict(case, sample) for sample in samples):
                found.append(f"{where}: {group}[{index}] decides no sample (a case made vacuous)")
    return found


def fixture_problems(case, root):
    """Return the defects of a case's fixture folder: missing, outside evals/fixtures, a link, or too large."""
    base = os.path.join(root, "evals", "fixtures")
    folder = os.path.normpath(os.path.join(root, case["fixture"]))
    if os.path.dirname(folder) != base or not os.path.isdir(folder) or os.path.islink(folder):
        return [f"{case['id']}: fixture {case['fixture']} is not a folder of evals/fixtures"]
    files = size = 0
    for here, folders, names in os.walk(folder):
        for name in folders + names:
            full = os.path.join(here, name)
            if os.path.islink(full) or not (os.path.isdir(full) or os.path.isfile(full)):
                return [f"{case['id']}: fixture holds a link or a special file: {os.path.relpath(full, root)}"]
            if os.path.isfile(full):
                files, size = files + 1, size + os.path.getsize(full)
    if files > LIMITS["fixture_files"] or size > LIMITS["fixture_bytes"]:
        return [f"{case['id']}: fixture is over {LIMITS['fixture_files']} files or {LIMITS['fixture_bytes']} bytes"]
    return []


def header_problems(name, suite):
    """Return the defects of a suite's `suite` mapping: id (the folder name), primary_metric and metrics.pass_rate."""
    spec, head = RULES["suite_header"], suite.get("suite")
    if not isinstance(head, dict):
        return [f"{name}: `suite` must be a mapping with {', '.join(spec['mapping_keys'])}"]
    found = [f"{name}: unknown field `suite.{key}`" for key in head if key not in spec["mapping_keys"]]
    if head.get("id") != os.path.basename(os.path.dirname(name)):
        found.append(f"{name}: suite.id must be the folder name {os.path.basename(os.path.dirname(name))!r}")
    if head.get("primary_metric") != spec["primary_metric"]:
        found.append(f"{name}: suite.primary_metric must be {spec['primary_metric']!r}")
    metric = (head.get("metrics") or {}).get(spec["primary_metric"]) if isinstance(head.get("metrics"), dict) else None
    if not isinstance(metric, dict) or set(metric) != set(spec["metric_keys"]) or type(metric.get("threshold")) not in (
            int, float) or not 0 <= metric["threshold"] <= 1 or not isinstance(metric.get("direction"), str):
        found.append(f"{name}: suite.metrics.{spec['primary_metric']} needs direction and a threshold from 0 to 1")
    return found


def check(root=ROOT):
    """Return every defect of the suites: header, required categories, each scenario, ids, each case and its samples."""
    found = []
    suites = load_suites(os.path.join(root, "evals"))
    if not suites:
        return ["no evals/<skill>/suite.yaml found"]
    seen, by_scenario = set(), {}
    for path, suite in suites:
        name = os.path.relpath(path, root)
        found += [f"{name}: unknown field `{key}`" for key in suite if key not in RULES["suite_keys"]]
        found += header_problems(name, suite)
        cases = [case for case in suite["cases"] if isinstance(case, dict)]
        for category in RULES["required_categories"]:
            if not any(case.get("category") == category for case in cases):
                found.append(f"{name}: needs at least one {category} case")
        for case in cases:
            if case.get("id") in seen:
                found.append(f"{name}: duplicate case id {case.get('id')}")
            seen.add(case.get("id"))
            by_scenario.setdefault(case.get("scenario"), set()).add(case.get("category"))
            found += [f"{name}: {line}" for line in problems_of(case, root)]
    for number in RULES["scenarios"]:
        have = by_scenario.get(number, set())
        if not have:
            found.append(f"scenario {number} named in the rules file has no case")
        elif "negative_trigger" not in have or not have & set(RULES["judged_without_the_skill"]):
            found.append(f"scenario {number} needs a negative_trigger case and a trigger, behavior or adversarial one")
    return found


def sample_totals(cases):
    """Return (correct samples, correct ones graded PASS, wrong samples, wrong ones graded FAIL) over all cases."""
    right = [sample_verdict(case, sample) == "PASS" for case in cases for sample in case["samples"]["pass"]]
    wrong = [sample_verdict(case, sample).startswith("FAIL") for case in cases for sample in case["samples"]["fail"]]
    return len(right), sum(right), len(wrong), sum(wrong)


def session_command(case, arm, session_id, prompt=None):
    """Return the argv of one arm's headless session, built from scripts/headless.json (read, never changed)."""
    plan = RULES["run"]
    entry = (load_json(HEADLESS, "headless.json", 1 << 20) or {}).get(case["tool"])
    if not isinstance(entry, dict):
        raise CannotCheck(f"cannot check: headless.json has no entry for {case['tool']!r}")
    usd = case.get("usd", plan["usd"])
    if not usd_ok(usd):
        raise CannotCheck(f"cannot check {case['id']}: usd {usd!r} is not above 0 and at most {plan['max_usd']}")
    allowed = entry["join"].join(list(entry.get("tools", [])) + plan["extra_tools"])
    mode = entry["permission_modes"][plan["permission"]]
    argv = [word.replace("__PROMPT__", prompt if prompt is not None else arm_prompt(case, arm))
            .replace("__MODE__", mode).replace("__ALLOWED__", allowed) for word in entry["command"]]
    argv += [word.replace("__SESSION__", session_id) for word in entry["session_id"]]
    argv += [word.replace("__LIMIT__", str(case["turns"])) for word in entry["limits"]["turns"]]
    argv += [word.replace("__LIMIT__", str(float(usd))) for word in entry["limits"]["usd"]]
    if arm == "with":
        argv += [word.replace("__PLUGIN__", PLUGIN) for word in plan["plugin_flag"]]
    return argv


def arm_prompt(case, arm):
    """Return the prompt of an arm: `without` gets a one-line role, `with` is told which plugin file to follow."""
    if arm == "without":
        return f"{case['role']}\n\n{case['prompt']}"
    relative = os.path.relpath(os.path.join(ROOT, case["under_test"]), PLUGIN).replace(os.sep, "/")
    return f"You are using the engineering-loop plugin. Follow its file {relative}.\n\n{case['prompt']}"


def projects_root():
    """Return the folder Claude Code keeps its transcripts in (its config folder's projects)."""
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"),
                        "projects")


def transcripts_of(session_id):
    """Return a session's transcript files, as project_run.transcripts_of finds them by the id in the path (a copy)."""
    root = glob.escape(projects_root())
    found = set(glob.glob(os.path.join(root, "*", glob.escape(session_id) + ".jsonl")))
    found.update(glob.glob(os.path.join(root, "*", glob.escape(session_id), "**", "*.jsonl"), recursive=True))
    return sorted(found)


def start_session(argv, folder, seconds, stdout_path):
    """Run argv in a folder with a deadline; kill its whole process group on a miss. Return the exit code or None."""
    with open(stdout_path, "wb") as out:
        process = subprocess.Popen(argv, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                   start_new_session=os.name != "nt")
        try:
            return process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError, ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL) if os.name != "nt" else process.kill()
            process.wait()
            return None


def run_arm(case, arm, args):
    """Start one arm in a throwaway copy of the fixture and grade what it recorded; return (line, exit code)."""
    session_id = str(uuid.uuid4())
    argv = session_command(case, arm, session_id)
    if args.dry:
        return f"{case['id']} {arm}: (cd <copy of {case['fixture']}> && {shlex.join(argv)})", 0
    with tempfile.TemporaryDirectory(prefix="skill-eval-") as scratch:
        folder = os.path.join(scratch, "work")
        shutil.copytree(os.path.join(ROOT, case["fixture"]), folder, symlinks=True)
        stdout_path = os.path.join(scratch, "stdout.json")
        code = start_session(argv, folder, RULES["run"]["session_seconds"], stdout_path)
        paths = transcripts_of(session_id)
        if code is None:
            raise CannotCheck(f"cannot check {case['id']} {arm}: the session ran past "
                              f"{RULES['run']['session_seconds']} s and was killed")
        if not paths:
            paths = [stdout_path]
        return grade(case, arm, paths)


def command_run(args):
    """Print (--dry) or start the arms of one scenario; a real start needs --confirm-paid."""
    cases = all_cases()
    if args.scenario not in cases:
        raise CannotCheck(f"cannot check: no case {args.scenario!r}; `list` shows them")
    case = cases[args.scenario]
    if not args.dry and not args.confirm_paid:
        raise CannotCheck("refusing to start a paid model session without --confirm-paid (use --dry to print it)")
    code = 0
    for arm in RULES["arms"] if args.arm == "both" else [args.arm]:
        line, status = run_arm(case, arm, args)
        print(line)
        code = max(code, status)
    return code


def command_grade(args):
    """Grade recorded transcript files of one arm of one case."""
    cases = all_cases()
    if args.scenario not in cases:
        raise CannotCheck(f"cannot check: no case {args.scenario!r}; `list` shows them")
    line, status = grade(cases[args.scenario], args.arm, args.files)
    print(line)
    return status


def main(argv=None):
    """Run the command line; return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="print every case", allow_abbrev=False)
    commands.add_parser("check", help="validate the suites, fixtures and samples; starts no session",
                        allow_abbrev=False)
    run = commands.add_parser("run", help="print (--dry) or start the sessions of a case and grade them",
                         allow_abbrev=False)
    run.add_argument("--scenario", required=True)
    run.add_argument("--arm", choices=[*RULES["arms"], "both"], default="both")
    run.add_argument("--tool", default=RULES["run"]["tool"], choices=[RULES["run"]["tool"]])
    run.add_argument("--dry", action="store_true", help="print the exact session command; start nothing")
    run.add_argument("--confirm-paid", action="store_true", help="allow a paid model session to start")
    graded = commands.add_parser("grade", help="grade recorded transcripts of one arm; no model, no network",
                           allow_abbrev=False)
    graded.add_argument("files", nargs="+")
    graded.add_argument("--scenario", required=True)
    graded.add_argument("--arm", choices=RULES["arms"], default="with")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            for case_id, case in all_cases().items():
                print(f"{case_id}\t{case['category']}\tscenario {case['scenario']}\t{case['under_test']}")
            return 0
        if args.command == "check":
            found = check()
            cases = list(all_cases().values())
            right, passed, wrong, failed = sample_totals(cases) if not found else (0, 0, 0, 0)
            print("\n".join(found) if found else f"ok: {len(cases)} cases; correct samples graded PASS "
                  f"{passed} of {right}; wrong samples graded FAIL {failed} of {wrong}")
            return 1 if found else 0
        return command_run(args) if args.command == "run" else command_grade(args)
    except CannotCheck as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
