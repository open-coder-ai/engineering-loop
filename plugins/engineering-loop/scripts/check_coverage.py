"""Check that every requirement in spec.md is covered in plan.md and verified in verify.md."""
import argparse
import contextlib
import io
import json
import os
import re
import sys

import collect_run_summary
import loop_folder
import select_checks
import verify_record
from check_sizing import parse_block, task_id
from loop_md import (console_replace, fence_marker, malformed_ids, read_text, requirement_rows, section, stop,
                     table_rows)

NUMBER = r"\d+(?:\.\d+)*"
SECTION_START = re.compile(rf"^\s*(?:#{{1,6}}\s+|[-*]\s+)?\**(?:§\s*)?({NUMBER})\**(?:[.):]\s|\s|$)")
MAX_RANGE = 500  # a Requirements range wider than this is a finding, not expanded
FILE_PATH = re.compile(r"(?<![\w/.-])(?:[\w.-]+/)*[\w-]+\.[A-Za-z][A-Za-z0-9]{1,7}(?![\w])|(?<![\w.-])[\w.-]+/[\w.-]+")


def duplicates(rows):
    """Return the requirement IDs that appear more than once, in first-seen order."""
    seen, repeated = set(), []
    for req_id, _ in rows:
        if req_id in seen and req_id not in repeated:
            repeated.append(req_id)
        seen.add(req_id)
    return repeated


def compare(spec_rows, other_rows, name, same_wording):
    """Return the findings for one file's requirement table against the spec's."""
    findings = [f"{name}: {req_id} appears more than once" for req_id in duplicates(other_rows)]
    other = dict(other_rows)
    for req_id, wording in spec_rows:
        if req_id not in other:
            findings.append(f"{name}: {req_id} is missing")
        elif same_wording and other[req_id] != wording:
            findings.append(
                f"{name}: {req_id} wording differs from the spec\n    spec: {wording}\n    {name}: {other[req_id]}"
            )
    spec_ids = {req_id for req_id, _ in spec_rows}
    for req_id in other:
        if req_id not in spec_ids:
            findings.append(f"{name}: {req_id} is not a requirement in the spec")
    return findings


def size_warnings(spec_dir):
    """Return a warning for each file path the spec's Size section names that plan.md never mentions."""
    if not os.path.exists(os.path.join(spec_dir, "plan.md")):
        return []
    size = "\n".join(section(read_text(os.path.join(spec_dir, "spec.md")), "Size")).replace("`", "")
    plan = read_text(os.path.join(spec_dir, "plan.md"))
    return [f"warning: spec.md Size names {path}, which plan.md does not mention (update the Size line if the plan "
            "chose other files)" for path in dict.fromkeys(FILE_PATH.findall(size)) if path not in plan]


HOW_TODAY = "how it works today"
MAX_LISTED = 2000  # more distinct paths than this under HOW_TODAY cannot be checked here
ABSENT = frozenset({"no", "not", "missing", "absent", "deleted", "removed", "generated", "ignored"})
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
GLOB = re.compile(r"[*?\[\]{}<>$|;&()=\\]")  # a pattern or a placeholder, not one file
CUT = re.compile("[:#@'\u2019\u2014\u2026(]")  # characters after which a path may end (see cut_at)
LINK = re.compile(r"\]\(<?([^()\s>]+)")


def heading_of(line):
    """Return (level, text without numbering, bold, trailing colon and hashes, lower case) for a heading, else None."""
    found = HEADING.match(line)
    if not found:
        return None
    text = found.group(2).strip().strip("*_ \t").rstrip("#").rstrip().rstrip(":").strip("*_ \t")
    return len(found.group(1)), text.lstrip("0123456789.) \t").lower()


def how_today_lines(plan_text):
    """Return [(line number, line)] under the 'How it works today' heading, at any level, fences skipped.

    The section runs to the next heading of the same or a higher level. Line numbers are carried, never searched for.
    An unclosed code fence is "cannot check": the rest of the plan would be hidden from this reader.
    """
    lines, level, fence = [], None, None
    for number, line in enumerate(plan_text.splitlines(), 1):
        marker = fence_marker(line, fence) if "`" in line or "~" in line else None
        if marker:
            fence = None if fence else marker
            continue
        if fence:
            continue
        head = heading_of(line) if "#" in line and not line.startswith(("\t", "    ")) else None
        if head:
            if level is not None and head[0] <= level:
                level = None
            if level is None and head[1].startswith(HOW_TODAY):
                level = head[0]
            continue
        if level is not None:
            lines.append((number, line))
    if fence:
        stop("plan.md has a code fence that is never closed, so the files it lists cannot be read")
    return lines


def cut_at(part):
    """Return part cut at the first CUT character after which a path cannot go on.

    Scanning left to right, cut where the text before the character already ends in an extension (a.py:12,
    a.md#/x) or no '/' follows it (a.py@v1, dir:12). Otherwise it is part of a folder name (tests/@x/gone.py).
    Limit: tests/fixtures:gone.py (an existing folder, a cut character, a missing file, no '/' after) is cut to the
    folder and passes; a file whose real name holds a cut character is checked on its prefix.
    """
    last, start, seen = part.rfind("/"), 0, 0
    for found in CUT.finditer(part):
        at = found.start()
        if last < at:
            return part[:at]
        slash = part.rfind("/", seen, at)  # each stretch of the token is searched once, so this is linear
        start, seen, back = (slash + 1 if slash >= 0 else start), at, at
        while back > start and part[back - 1].isascii() and part[back - 1].isalnum():
            back -= 1
        if back < at and back > start and part[back - 1] == ".":
            return part[:at]
    return part


def candidate(token, tops):
    """Return the paths a token names: a comma separates tokens; each is a path with a '/' and a top-level first folder.

    A URL or a brace pattern ({a,b}) is not split and names no path.
    """
    if "://" in token or "{" in token:
        return []
    paths = []
    for part in token.strip().split(","):
        part = cut_at(part.strip().rstrip(";:.)]>\"'*|"))
        part = part[2:] if part.startswith("./") else part
        if "/" in part and part.split("/", 1)[0] in tops and not GLOB.search(part) and "\0" not in part:
            paths.append(part)
    return paths


def line_paths(line, tops):
    """Return [(path, is a link target)] the line names: links, backticked single tokens, bare tokens with an extension.

    Link syntax inside a code span is not a link. Linear time.
    """
    if "/" not in line:
        return []
    spans = re.findall(r"`([^`\n]+)`", line)
    plain = re.sub(r"`[^`\n]*`", " ", line)
    found = [(path, True) for target in LINK.findall(plain) for path in candidate(target, tops)]
    bare = [word.lstrip("([<\"'*|").rstrip(",;:.)]>\"'*|") for word in plain.split()]
    found += [(path, False) for span in spans if len(span.split()) == 1 for path in candidate(span, tops)]
    found += [(path, False) for word in bare if "." in word.rsplit("/", 1)[-1].strip(".")
              for path in candidate(word, tops)]
    return found


def says_absent(line):
    """Say whether the line has a whole word that says something is absent (a known limit: any such word counts)."""
    words = (word.strip(",;:.()[]\"'").lower() for word in re.sub(r"`[^`\n]*`", " ", line).split())
    return any(word in ABSENT for word in words)


def problem(base, path):
    """Return None when path is a file or folder inside base, else 'link' (resolves outside) or 'missing'."""
    full = os.path.join(base, os.path.normpath(path))
    try:
        os.lstat(full)
        if os.path.commonpath([os.path.realpath(base), os.path.realpath(full)]) != os.path.realpath(base):
            return "link"
        os.stat(full)
    except (OSError, ValueError):
        return "missing"
    return None


def missing_files(plan_text, repo, plan_dir=None):
    """Return (findings, not-checked lines): each file '## How it works today' lists that is not in the checkout.

    Only lstat and stat are used, so a FIFO or a device is never opened. A link whose target is outside the checkout
    or cannot be resolved is a finding too. A line that says something is absent exempts the paths on it, printed.
    A markdown link target also passes when it exists beside the plan file (inside that folder).
    """
    if not os.path.isdir(repo):
        stop(f"--repo {repo} is not a folder, so the files the plan lists cannot be checked")
    tops = set(os.listdir(repo))
    listed, findings, skipped = {}, [], []
    for number, line in how_today_lines(plan_text):
        paths = line_paths(line, tops)
        if paths and says_absent(line):
            skipped += [f"not checked: {path} (the line says it is absent)" for path, _ in paths]
            continue
        for path, is_link in paths:
            listed.setdefault(path, (number, is_link))
        if len(listed) > MAX_LISTED:
            stop(f"plan.md lists more than {MAX_LISTED} distinct files under 'How it works today'; cannot check them")
    for path, (number, is_link) in listed.items():
        why = problem(repo, path)
        if why and is_link and plan_dir and problem(plan_dir, path) is None:
            why = None
        if why == "link":
            findings.append(f"plan.md line {number}: {path} is a link out of the checkout (not read)")
        elif why:
            findings.append(f"plan.md line {number}: {path} is listed as existing but is not in the checkout")
    return findings, list(dict.fromkeys(skipped))


TASK_LINE = re.compile(r"^\s*[-*]\s*(?:Do|Test files|Sizing):")


def task_file_findings(plan_text, repo):
    """Return (findings, not-checked lines) for the files a task's Do, Test files and Sizing lines name.

    Same path rule as missing_files (line_paths). A path is exempt when a line of the same task that names it says it
    is absent (says_absent, e.g. "not yet"), printed as not checked. Each finding names the task and the path.
    """
    if not os.path.isdir(repo):
        stop(f"--repo {repo} is not a folder, so the files the plan lists cannot be checked")
    tops = set(os.listdir(repo))
    findings, skipped = [], []
    for task in dict.fromkeys(task for task in map(task_id, section(plan_text, "Tasks")) if task):
        named, absent = {}, set()
        for line in task_entry(plan_text, task):
            for path, _ in line_paths(line, tops) if "/" in line else []:
                if says_absent(line.split("\u00b7")[0]):  # the Sizing flags ("[no]") come after the first dot
                    absent.add(path)
                if TASK_LINE.match(line):
                    named.setdefault(path, None)
        if len(named) > MAX_LISTED:
            stop(f"plan.md {task} names more than {MAX_LISTED} distinct files; cannot check them")
        for path in named:
            if path in absent:
                skipped.append(f"not checked: {path} (the line says it is absent)")
            elif (why := problem(repo, path)) == "link":
                findings.append(f"{task}: {path} is a link out of the checkout (not read)")
            elif why:
                findings.append(f"{task}: {path} is named in a task line but is not in the checkout "
                                "(a file the task creates goes on a line that says \"not yet\")")
    return findings, skipped


def entry_field(text, name):
    """Return the text after 'name:' on a task entry's lines up to the next '·' or line end, or None."""
    found = re.search(rf"{name}:[ \t]*([^·\n]*)", text)
    return found.group(1).strip() if found else None


def listed(value):
    """Return the items of a comma list with brackets and backticks stripped; empty for 'none' or a placeholder."""
    items = [item.strip(" `[]") for item in (value or "").split(",")]
    return [item for item in items if item and item.lower() != "none" and not item.startswith("paths")]


def cycle_in(after):
    """Return a task on a dependency cycle, or None."""
    state = {}

    def visit(task):
        """Depth-first walk; True when a task is reached again while still open."""
        if state.get(task) == 1:
            return True
        if state.get(task) == 2:
            return False
        state[task] = 1
        if any(visit(parent) for parent in after.get(task, ()) if parent in after):
            return True
        state[task] = 2
        return False

    return next((task for task in after if visit(task)), None)


def pack_file(areas, name):
    """Return the pack file of an area."""
    return areas.get(name, {}).get("pack") or os.path.join(select_checks.PACKS, name + ".md")


def planned_areas(entry_text):
    """Return the areas a task's 'Checks:' line lists, in order."""
    return [name.strip().lower() for name in listed((entry_field(entry_text, "Checks") or "").split("<!--")[0])]


def known_areas(areas, entry_text):
    """Return (the planned areas that are check packs, a finding for each name that is not one)."""
    planned = planned_areas(entry_text)
    return [name for name in planned if name in areas], [
        f"Checks names {name}, which is not a check pack (known: {', '.join(sorted(areas))})"
        for name in planned if name not in areas]


def cited_ids(value):
    """Return (the IDs a Requirements cell names, upper-cased, R1-R3 and R3-R1 expanded; the ranges it cannot expand).

    An ID is a whole word of ASCII digits: PR5, HR2 and R\u0661 name no requirement. A range it cannot expand spans
    more than MAX_RANGE IDs or ends in something that is not an ID (R1-R3a).
    """
    ids, wide = [], []
    for match in re.finditer(r"\bR([0-9]+)\b(?:\s*[-\u2013]\s*(R\w*|[0-9]\w*))?", value or "", re.I):
        end = re.fullmatch(r"R?([0-9]+)", match.group(2) or match.group(1), re.I)
        first, last = sorted((match.group(1), end.group(1) if end else "0"), key=int)
        if not end or len(first.lstrip("0")) > 9 or len(last.lstrip("0")) > 9 or int(last) - int(first) >= MAX_RANGE:
            wide.append(match.group(0))
            continue
        ids += [f"R{n}" for n in range(int(first), int(last) + 1)]
    return list(dict.fromkeys(ids)), wide


def span_finding(span):
    """Return why a Requirements cell's range cannot be expanded."""
    if not re.fullmatch(r"R[0-9]+\s*[-\u2013]\s*R?[0-9]+", span, re.I):
        return f"Requirements names {span}, a range whose end is not a requirement ID (write R1-R3)"
    return f"Requirements names {span}, a range of more than {MAX_RANGE} IDs (name them, or split it)"


ROLLBACK_MARKER = "<!-- template: rollback-line -->"  # the plan template writes it; an older plan has none
FIELDS = ("Requirements", "Approach sections", "After", "Do", "Done when", "Test files", "Interfaces", "Sizing", "Risk",
          "Checks", "Rollback")
TASK_REF = re.compile(r"\bT[0-9]+(?![0-9A-Za-z_])", re.IGNORECASE)
LIKE_HEADING = re.compile(r"^\s*#{1,6}\s*T[0-9]+(?![0-9A-Za-z_])", re.IGNORECASE)


def entry_problems(task, lines):
    """Return a finding for each field the entry gives twice, and each other line that reads as a task heading."""
    text = "\n".join(lines)
    found = [f"{task}: the entry gives '{name}:' {count} times; give each field once"
             for name in FIELDS if (count := len(re.findall(rf"(?:^[ \t]*[-*+]?[ \t]*|·[ \t]*){re.escape(name)}:",
                                                            text, re.MULTILINE))) > 1]
    return found + [f"{task}: the entry holds '{line.strip()}', which reads as a task heading; write each task under "
                    "its own '### T..' heading, once" for line in lines[1:] if LIKE_HEADING.match(line)]


DASH = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
NO_REASON = re.compile(rf"(?:(?:none|n/?a|tbd)[\s:.]*|[{DASH}]+[\s:.]*)+", re.IGNORECASE)
ROLLBACK_LINE = re.compile(
    r"^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d+[.)])[ \t]+)?(?:\*\*|__)?rollback(?::(?:\*\*|__)?|(?:\*\*|__):)[ \t]*([^\n]*)",
    re.IGNORECASE | re.MULTILINE)


def rollback_finding(text):
    """Return why a data or migration task's own 'Rollback:' line is not an answer, or None when it is one."""
    found = ROLLBACK_LINE.search(text)
    value = re.sub(r"<!--.*?(?:-->|$)", "", found.group(1) if found else "").strip(" `[]*_\t")
    if not value or value.lower().startswith("how it is undone"):
        return ("data or migration is yes, so a line starting 'Rollback:' (any case) must say how it is undone, or "
                "'none: [the reason]'")
    if NO_REASON.fullmatch(value):
        return f"Rollback is '{value}' with no reason; write 'none: [why nothing needs undoing]'"
    return None


def begun_from_marked_template(spec_dir):
    """Say whether the run log's first plan-stage begin recorded the template that carries the rollback marker.

    A log that cannot be read or parsed counts as no record. Limit: this guards accidental marker loss; deleting or
    editing the run log gets past it, and the gate layer, not this check, guards the log.
    """
    if not spec_dir:
        return False
    try:
        with open(collect_run_summary.log_path(spec_dir), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        first = next((event for event in events if event["kind"] == "start" and event.get("stage") == "plan"), None)
        return bool(first) and f"<!-- template: {first.get('plan_template')} -->" == ROLLBACK_MARKER
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def task_findings(plan_text, repo, notes=None, spec_dir=None):
    """Return (findings, the pack files of the planned areas) for the plan's tasks: the plan stage's own checks.

    A plan without the template's rollback marker is not refused for a missing Rollback line; a note is appended to
    notes. A plan whose first plan-stage begin recorded the marked template is refused when the marker is gone.
    """
    ids = [task for task in map(task_id, section(plan_text, "Tasks")) if task]
    if not ids:
        return ["plan.md has no tasks (### T01: ...)"], []
    areas = select_checks.load_areas(select_checks.AREAS_FILE, select_checks.project_checks(repo, None))
    sensitive = select_checks.sensitive_paths(repo, None)
    findings, after, owner, packs = [], {}, {}, []
    marked = ROLLBACK_MARKER in plan_text
    if not marked and begun_from_marked_template(spec_dir):
        marked = True
        findings.append(f"plan.md lacks the line {ROLLBACK_MARKER}, which the template it was begun from carries; "
                        "put it back at the top, so the Rollback check applies")
    known = [cells[0] for cells in table_rows(section(plan_text, "Requirement coverage"))]
    named = set()
    findings += [f"{task}: more than one task is headed ### {task} (give each task its own ID)"
                 for task in duplicates((task, None) for task in ids)]
    ids = list(dict.fromkeys(ids))
    for task in ids:
        findings += entry_problems(task, task_entry(plan_text, task))
        text = "\n".join(task_entry(plan_text, task))
        cited, wide = cited_ids(entry_field(text, "Requirements"))
        findings += [f"{task}: {span_finding(span)}" for span in wide]
        if not cited and not wide:
            findings.append(f"{task}: no requirement named (Requirements: R1, R2, ...; every task serves one)")
        for ref in cited:
            if ref not in known:
                findings.append(f"{task}: Requirements names {ref}, which is not in the coverage table")
        named.update(cited)
        why = io.StringIO()
        try:
            with contextlib.redirect_stderr(why):
                block = parse_block((re.search(r"Sizing:(.*)", text) or [None, ""])[1])
        except SystemExit:
            reason = why.getvalue().strip()[len("error: "):] or "files, module, the three flags, → small or full"
            findings.append(f"{task}: the sizing block is missing or incomplete ({reason})")
            continue
        after[task] = [ref.upper() for ref in TASK_REF.findall(entry_field(text, "After") or "")]
        for ref in after[task]:
            if ref not in ids or ref == task:
                findings.append(f"{task}: After names {ref}, which is not another task of the plan")
        raw = (entry_field(text, "Test files") or "").strip(" `[]")
        tests = listed(raw)
        if not raw or raw.startswith("paths"):
            findings.append(f"{task}: no 'Test files:' line (paths each added to by this task only, or 'none')")
        for path in tests:
            if owner.setdefault(path, task) != task:
                findings.append(f"{task}: test file {path} is also {owner[path]}'s (a shared file changes a hash)")
        interfaces = entry_field(text, "Interfaces")
        if not interfaces:
            findings.append(f"{task}: no 'Interfaces:' line (names and signatures, or 'none')")
        elif block["public_interface"] and interfaces.lower().startswith("none"):
            findings.append(f"{task}: public interface is yes, so Interfaces: must name them")
        found = select_checks.areas_of_plan(areas, plan_text, task, sensitive)
        planned, unknown = known_areas(areas, text)
        findings += [f"{task}: {finding}" for finding in unknown]
        findings += [f"{task}: Checks lacks {name} ({why})" for name, why in sorted(found.items())
                     if name not in planned]
        if block["data_or_migration"] and (problem := rollback_finding(text)):
            if marked:
                findings.append(f"{task}: {problem}")
            elif notes is not None:
                notes.append(f"note: {task} is data or migration yes with no usable Rollback line; this plan predates "
                             "the Rollback rule")
        risk = (re.search(r"Risk:\s*(\w+)", text) or [None, ""])[1].lower()
        heavy = block["public_interface"] or bool({"security", "data", "infra"} & set(found))
        if heavy and risk != "high":
            findings.append(f"{task}: touches security, data, a public interface or infra, so Risk must be high")
        if risk == "high" and block["path"] != "full":
            findings.append(f"{task}: Risk is high, so the path must be full, not {block['path'] or 'empty'}")
        packs += [pack_file(areas, name) for name in planned]
    findings += [f"{req_id}: no task names it (add it to a task's Requirements:)"
                 for req_id in dict.fromkeys(known) if req_id not in named]
    cycle = cycle_in(after)
    if cycle:
        findings.append(f"task order has a cycle through {cycle}")
    return findings, sorted(dict.fromkeys(packs))


def check(spec_dir, stage, repo=None):
    """Return (requirement count, findings) for the spec folder at the given stage."""
    spec_text = read_text(os.path.join(spec_dir, "spec.md"))
    spec_rows = requirement_rows(spec_text, "Requirements")
    bad = malformed_ids(spec_text, "Requirements")
    if bad:
        return len(spec_rows), [
            f"spec.md: '{token}' is not a requirement ID; an ID is R and digits only (R1, R2, ...): renumber it"
            for token in bad
        ]
    if not spec_rows:
        stop("spec.md has no requirement rows (R1, R2, ...) under '## Requirements'")
    findings = [f"spec.md: {req_id} appears more than once" for req_id in duplicates(spec_rows)]
    plan_rows = requirement_rows(read_text(os.path.join(spec_dir, "plan.md")), "Requirement coverage")
    findings += compare(spec_rows, plan_rows, "plan.md", same_wording=True)
    if stage == "verify":
        read_text(os.path.join(spec_dir, "verify.md"))
        findings += [finding for finding in verify_record.problems(spec_dir, repo) if not finding.startswith("spec.md")]
    return len(spec_rows), findings


def task_entry(plan_text, task):
    """Return the lines of one task's entry under '## Tasks', from its '### T01' heading to the next one."""
    lines, inside = [], False
    for line in section(plan_text, "Tasks"):
        if task_id(line):
            inside = task_id(line) == task.upper()
        if inside:
            lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def approach_text(plan_text, number):
    """Return the lines of the numbered approach section, its sub-sections included; empty when it is not there."""
    lines, inside = [], False
    for line in section(plan_text, "Approach"):
        start = SECTION_START.match(line)
        if start:
            inside = start.group(1) == number or (inside and start.group(1).startswith(number + "."))
        if inside:
            lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def show_task(spec_dir, task, repo="."):
    """Print one task's entry, the approach sections it cites and its coverage rows; return 1 when one is missing."""
    plan_text = read_text(os.path.join(spec_dir, "plan.md"))
    entry = task_entry(plan_text, task)
    if not entry:
        stop(f"plan.md has no task {task} under '## Tasks'")
    headings = [line for line in entry if task_id(line) == task.upper()]
    if len(headings) > 1:
        stop(f"plan.md has {len(headings)} tasks headed ### {task}; give each task its own ID, then run the plan check")
    text = "\n".join(entry)
    areas = select_checks.load_areas(select_checks.AREAS_FILE, select_checks.project_checks(repo, None))
    wanted, wide = cited_ids(entry_field(text, "Requirements"))
    numbers = re.findall(NUMBER, (re.search(r"Approach sections:\s*([^·\n]*)", text) or [None, ""])[1])
    print(f"task {task} in plan.md")
    print(text)
    findings = [span_finding(span) for span in wide] + [
        finding.split(": ", 1)[1] for finding in entry_problems(task.upper(), entry)]
    for number in numbers:
        found = approach_text(plan_text, number)
        print(f"\napproach section {number}:")
        print("\n".join(found) if found else "(not found: read '## Approach' in plan.md)")
        if not found:
            findings.append(f"approach section {number} is not in plan.md")
    rows = {cells[0]: cells for cells in table_rows(section(plan_text, "Requirement coverage"))}
    print("\ncoverage rows:")
    for req_id in wanted:
        if req_id in rows:
            print("| " + " | ".join(rows[req_id]) + " |")
        else:
            findings.append(f"{req_id} has no coverage row")
    planned, unknown = known_areas(areas, text)
    findings += unknown
    print("\ncheck packs (as planned): " + (", ".join(pack_file(areas, name) for name in planned) or "none"))
    print(f"security reviewer agent: {'yes' if set(planned) & set(select_checks.OWN_SESSION) else 'no'}")
    for finding in findings:
        print(f"- missing: {finding}")
    if not wanted and not wide:
        print(f"- missing: {task} lists no requirements")
        return 1
    return 1 if findings else 0


def main(argv=None):
    """Run the check; exit 0 when covered, 1 when not, 2 when the files cannot be read."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument(
        "--stage",
        choices=("plan", "verify"),
        default="verify",
        help="plan: spec.md against plan.md only; verify (default): verify.md as well",
    )
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--task", help="print one task's entry, approach sections and coverage rows only")
    args = parser.parse_args(argv)
    if args.task:
        return show_task(args.spec_dir, args.task, args.repo)
    if args.stage == "verify" and loop_folder.mode(args.repo):
        stop(f"--repo {args.repo} is in folder mode: the verify record is not checked in folder mode yet, "
             "so the evidence was not checked; use --stage plan")
    if args.stage == "verify" and not verify_record.in_repo(args.repo):
        stop(f"--repo {args.repo} is not a git repository with a commit, so the evidence cannot be checked; "
             "name the production repo")
    repo = args.repo if args.stage == "verify" else None
    try:
        count, findings = check(args.spec_dir, args.stage, repo)
    except verify_record.TooManyRows as error:
        stop(f"REFUSED, {error}; nothing was checked")
    packs = []
    plan_path = os.path.join(args.spec_dir, "plan.md")
    if args.stage == "plan" and os.path.exists(plan_path):
        plan_text = read_text(plan_path)
        notes = []
        more, packs = task_findings(plan_text, args.repo, notes, args.spec_dir)
        absent, not_checked = missing_files(plan_text, args.repo, args.spec_dir)
        named, not_named = task_file_findings(plan_text, args.repo)
        findings += more + absent + named
        not_checked = list(dict.fromkeys(not_checked + not_named))
        for line in [*notes, *not_checked]:
            print(line)
    files = "plan.md" if args.stage == "plan" else "plan.md and verify.md"
    for warning in size_warnings(args.spec_dir) if args.stage == "plan" else []:
        print(warning)
    if findings:
        print(f"coverage: FAIL ({len(findings)} finding(s), {count} requirement(s) in spec.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"coverage: ok ({count} requirement(s) in spec.md, all in {files})")
    if args.stage == "plan":
        print("plan tasks: ok (sizing blocks, order, test files, interfaces, risk and Checks against the areas)")
        print("check packs for the challenger: " + (", ".join(packs) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
