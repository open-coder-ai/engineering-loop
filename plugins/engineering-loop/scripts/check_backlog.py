"""Check a project folder (brief, rules, decisions, backlog), approve it with file hashes, verify the approval."""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys

from loop_md import read_text, section, stop, table_rows, write_atomic

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md")
EXTRA_FOLDERS = ("checks", "reference")
APPROVAL = "approval.json"
SETTINGS = "engineering-loop.md"
AREAS = ("api", "ui", "data", "security", "infra", "dependencies", "docs")
PACK_SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")
SECTIONS = {
    "brief.md": ("Goal", "Users", "Goals", "Not doing", "Milestones"),
    "rules.md": ("Sensitive paths", "Paths the loop must not change"),
    "decisions.md": ("Stack", "Allowed dependencies"),
}
PREFLIGHT_LABELS = ("Production repo", "Project branch", "Unit tests", "CI", "Budget")
FIELDS = ("Milestone", "After", "Kind", "Goal", "Must", "Not doing", "Goals", "Rules", "Decisions", "Areas",
          "Human checks", "Size")
REQUIRED = FIELDS[1:]
KINDS = ("skeleton", "feature")
ENFORCEMENTS = ("test", "guardrail", "sensitive path", "check pack", "gate")
ID_FORMS = {"G": r"G\d+", "P": r"P\d+", "D": r"D\d+", "W": r"W\d{3}", "H": r"H\d+"}
DEFAULT_LIMIT = 6
AGENT_ENV = ("CLAUDECODE", "AI_AGENT", "CHOCK_AGENT_COMMIT")
NOT_AN_AGENT = ("", "0", "false", "no", "off")
EMPTY = ("", "none", "n/a", "-")


def sha256(path):
    """Return the sha256 of a file, with line endings read as LF so a checkout on Windows hashes the same."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()


def folder_of(path):
    """Return the folder holding the six files: the argument itself, or its project/ subfolder."""
    inner = os.path.join(path, "project")
    if os.path.isdir(inner) and not os.path.exists(os.path.join(path, "brief.md")):
        return inner
    return path


def tracked_files(folder):
    """Return {relative path: sha256} for the six files and everything under checks/ and reference/."""
    found = {name: sha256(os.path.join(folder, name)) for name in FILES if os.path.isfile(os.path.join(folder, name))}
    for sub in EXTRA_FOLDERS:
        for root, _, names in os.walk(os.path.join(folder, sub)):
            for name in names:
                if not name.startswith("."):
                    full = os.path.join(root, name)
                    found[os.path.relpath(full, folder).replace(os.sep, "/")] = sha256(full)
    return dict(sorted(found.items()))


def ids_in(rows, letter):
    """Return (well-formed IDs in order, malformed first cells) among table rows whose first cell looks like an ID."""
    form, loose = re.compile(ID_FORMS[letter]), re.compile(rf"^{letter}[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
    good = [cells[0] for cells in rows if form.fullmatch(cells[0])]
    bad = [cells[0] for cells in rows if loose.match(cells[0]) and not form.fullmatch(cells[0])]
    return good, bad


def id_findings(name, letter, rows):
    """Return the findings for malformed and repeated IDs of one letter, and the set of the good ones."""
    good, bad = ids_in(rows, letter)
    findings = [f"{name}: '{token}' is not a {letter} ID; an ID is {ID_FORMS[letter].replace(chr(92), '')} "
                f"({letter}1 style, no other characters)" for token in bad]
    findings += [f"{name}: {token} is used more than once" for token in dict.fromkeys(good) if good.count(token) > 1]
    return findings, set(good)


def words(value):
    """Return the IDs and names in a list cell, split at commas, dots between spaces, 'and' and semicolons."""
    return [part.strip(" `") for part in re.split(r"\s*(?:,|;|·|\band\b)\s*", value) if part.strip(" `")]


def is_empty(value):
    """Say whether a field's value says nothing (blank, none, or an unfilled [placeholder])."""
    text = value.strip().strip("`").lower()
    return text in EMPTY or (text.startswith("[") and text.endswith("]"))


def parse_items(text):
    """Return the backlog's items as (heading token, title, {field: value}, must lines) in order."""
    items, current = [], None
    for line in text.splitlines():
        heading = re.match(r"^###\s+(\S+?):?(?:\s+(.*))?$", line)
        if heading:
            current = [heading.group(1).rstrip(":"), (heading.group(2) or "").strip(), {}, [], None]
            items.append(current)
            continue
        if re.match(r"^#{1,2}\s", line):
            current = None
        if current is None:
            continue
        top = re.match(r"^- (.*)$", line)
        nested = re.match(r"^\s{2,}[-*]\s+(.*\S)", line)
        if top:
            current[4] = None
            for part in re.split(r"\s+·\s+", top.group(1)):
                key = re.match(rf"^({'|'.join(FIELDS)}):\s*(.*)$", part)
                if key:
                    current[4] = key.group(1)
                    current[2][key.group(1)] = key.group(2).strip()
                elif current[4]:
                    current[2][current[4]] += " · " + part
        elif nested and current[4] == "Must":
            current[3].append(nested.group(1))
    return [tuple(item[:4]) for item in items]


def size_limits(settings_path):
    """Return (most Must lines, most tasks) from the settings file's 'Item size limit' line, six and six if none."""
    if os.path.isfile(settings_path):
        found = re.search(r"^-\s*Item size limit:\s*\[?(\d+)\]?[^\d\n]*\[?(\d+)\]?", read_text(settings_path),
                          re.MULTILINE)
        if found:
            return int(found.group(1)), int(found.group(2))
    return DEFAULT_LIMIT, DEFAULT_LIMIT


def cycle_in(after):
    """Return one dependency cycle as a list of IDs, or an empty list when there is none."""
    state, path = {}, []

    def visit(node):
        """Depth-first walk; return a cycle when it meets a node already on the path."""
        if state.get(node) == "done":
            return []
        if state.get(node) == "open":
            return path[path.index(node):] + [node]
        state[node] = "open"
        path.append(node)
        for nxt in after.get(node, ()):
            if nxt in after and (found := visit(nxt)):
                return found
        path.pop()
        state[node] = "done"
        return []

    for start in after:
        if found := visit(start):
            return found
    return []


def preflight_value(text, label):
    """Return the value after 'label:' on a preflight line, backticks removed, or None when the label is absent."""
    for line in text.splitlines():
        for part in re.split(r"\s+·\s+", line.lstrip("- ")):
            if part.startswith(label + ":"):
                return part[len(label) + 1:].strip().strip("`").strip()
    return None


def pack_findings(folder):
    """Return the findings for each project check pack under checks/ and the set of pack names."""
    findings, names = [], set()
    pack_dir = os.path.join(folder, "checks")
    for name in sorted(os.listdir(pack_dir)) if os.path.isdir(pack_dir) else []:
        if not name.endswith(".md"):
            continue
        names.add(name[: -len(".md")])
        text = read_text(os.path.join(pack_dir, name))
        have = {line[3:].strip().lower() for line in text.splitlines() if line.startswith("## ")}
        findings += [f"checks/{name}: section '## {title}' is missing (a pack has {', '.join(PACK_SECTIONS)})"
                     for title in PACK_SECTIONS if title.lower() not in have]
    return findings, names


def check_rules(text, items_ids, packs):
    """Return (findings, rule IDs, rule IDs by row) for rules.md's table of rules."""
    rows = [cells for cells in table_rows(text.splitlines()) if cells and re.match(r"^P", cells[0], re.IGNORECASE)]
    findings, known = id_findings("rules.md", "P", rows)
    for cells in rows:
        if cells[0] not in known or len(cells) < 5:
            continue
        rule, enforced, source = cells[0], cells[2], cells[4]
        tokens = [part.strip() for part in re.split(r"\s*[·,;]\s*", enforced.replace("`", "")) if part.strip()]
        if is_empty(enforced) or not tokens:
            findings.append(f"rules.md: {rule} names no enforcement (one of {', '.join(ENFORCEMENTS)})")
            continue
        for token in tokens:
            kind, _, argument = token.partition(":")
            kind, argument = kind.strip().lower(), argument.strip()
            if kind not in ENFORCEMENTS:
                findings.append(f"rules.md: {rule} names '{token}', which is not an enforcement "
                                f"({', '.join(ENFORCEMENTS)})")
            elif kind in ("guardrail", "check pack") and not argument:
                what = "policy id" if kind == "guardrail" else "name"
                findings.append(f"rules.md: {rule} names {kind} with no {what}")
            elif kind == "check pack" and argument and argument not in AREAS and argument not in packs:
                findings.append(f"rules.md: {rule} names check pack '{argument}', neither built in nor in checks/")
            elif kind == "test" and (is_empty(source) or source not in items_ids):
                findings.append(f"rules.md: {rule} names test but its 'From item' ({source or 'blank'}) is not an item")
    return findings, known


def check_items(items, ctx):
    """Return the findings for the backlog's items, given the IDs the other files define in ctx."""
    findings, names = [], [token for token, _, _, _ in items]
    after = {}
    max_must, max_tasks = ctx["limits"]
    for token, _, fields, must in items:
        if not re.fullmatch(ID_FORMS["W"], token):
            findings.append(f"backlog.md: '{token}' is not a W ID; an ID is W and three digits (W001)")
            continue
        label = f"backlog.md: {token}"
        findings += [f"{label} lacks the field '{name}'" for name in REQUIRED
                     if name != "Must" and not fields.get(name, "").strip()]
        if not must:
            findings.append(f"{label} has no 'Must' line")
        if len(must) > max_must:
            findings.append(f"{label} has {len(must)} 'Must' lines, over the limit of {max_must}")
        size = re.search(r"(\d+)", fields.get("Size", ""))
        if fields.get("Size", "").strip() and not size:
            findings.append(f"{label} 'Size' has no number of tasks ('about 4 tasks')")
        elif size and int(size.group(1)) > max_tasks:
            findings.append(f"{label} is about {size.group(1)} tasks, over the limit of {max_tasks}")
        kind = fields.get("Kind", "").strip().lower()
        if kind and kind not in KINDS:
            reason = "the driver makes those" if kind == "repair" else f"one of {', '.join(KINDS)}"
            findings.append(f"{label} Kind '{kind}' is not allowed in a backlog ({reason})")
        after[token] = [] if is_empty(fields.get("After", "none")) else words(fields.get("After", ""))
        for name, letter, known in (("Goals", "G", ctx["goals"]), ("Rules", "P", ctx["rules"]),
                                    ("Decisions", "D", ctx["decisions"]), ("Human checks", "H", ctx["human"])):
            value = fields.get(name, "")
            named = [] if is_empty(value) else words(value)
            if name == "Goals" and value.strip() and not named:
                findings.append(f"{label} names no goal")
            findings += [f"{label} names {name.lower().rstrip('s')} {ref}, which does not exist"
                         for ref in named if ref not in known]
        for area in [] if is_empty(fields.get("Areas", "none")) else words(fields.get("Areas", "")):
            if area.lower() not in AREAS and area not in ctx["packs"]:
                findings.append(f"{label} area '{area}' is neither a built-in area nor a pack in checks/")
    for token, targets in after.items():
        findings += [f"backlog.md: {token} comes after {ref}, which does not exist"
                     for ref in targets if ref not in after]
    cycle = cycle_in({token: [ref for ref in targets if ref in after] for token, targets in after.items()})
    if cycle:
        findings.append(f"backlog.md: dependencies form a cycle: {' -> '.join(cycle)}")
    return findings, names


def check_folder(folder, settings):
    """Return (item count, findings) for a project folder."""
    missing = [name for name in FILES if not os.path.isfile(os.path.join(folder, name))]
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    text = {name: read_text(os.path.join(folder, name)) for name in FILES}
    findings = []
    for name, titles in SECTIONS.items():
        have = {line[3:].strip().lower() for line in text[name].splitlines() if line.startswith("## ")}
        findings += [f"{name}: section '## {title}' is missing" for title in titles if title.lower() not in have]
    findings += [f"preflight.md: the line '{label}:' is missing" for label in PREFLIGHT_LABELS
                 if preflight_value(text["preflight.md"], label) is None]
    pack_found, packs = pack_findings(folder)
    findings += pack_found
    goal_rows = table_rows(section(text["brief.md"], "Goals"))
    found, goals = id_findings("brief.md", "G", goal_rows)
    findings += found
    decision_rows = [c for c in table_rows(text["decisions.md"].splitlines()) if re.match(r"^D", c[0], re.IGNORECASE)]
    found, decisions = id_findings("decisions.md", "D", decision_rows)
    findings += found
    human_rows = [c for c in table_rows(text["human-checks.md"].splitlines()) if re.match(r"^H", c[0], re.IGNORECASE)]
    found, human = id_findings("human-checks.md", "H", human_rows)
    findings += found
    items = parse_items(text["backlog.md"])
    if not [line for line in text["backlog.md"].splitlines() if re.match(r"^## M\d+\b", line)] or not items:
        findings.append("backlog.md: needs a milestone ('## M1: name') with at least one item ('### W001: title')")
    if not goals and not any("'## Goals' is missing" in finding for finding in findings):
        findings.append("brief.md: no goal rows (G1, G2, ...) under '## Goals'")
    ctx = {"goals": goals, "decisions": decisions, "human": human, "packs": packs, "limits": size_limits(settings)}
    item_ids = {token for token, _, _, _ in items}
    rule_found, ctx["rules"] = check_rules(text["rules.md"], item_ids, packs)
    findings += rule_found
    item_found, names = check_items(items, ctx)
    findings += item_found
    well_formed = [token for token in names if re.fullmatch(ID_FORMS["W"], token)]
    findings += [f"backlog.md: {token} is used more than once" for token in dict.fromkeys(well_formed)
                 if well_formed.count(token) > 1]
    named = {ref for _, _, fields, _ in items for ref in words(fields.get("Goals", ""))}
    findings += [f"brief.md: goal {goal} is named by no item" for goal in goal_rows_in_order(goal_rows, goals)
                 if goal not in named]
    tests = preflight_value(text["preflight.md"], "Unit tests")
    first = items[0] if items else None
    if tests is not None and is_empty(tests):
        if not first or first[2].get("Kind", "").strip().lower() != "skeleton" or not is_empty(
                first[2].get("After", "none")):
            findings.append("backlog.md: the repo has no working test command, so the first item must be a "
                            "'skeleton' item with 'After: none'")
    return len(items), findings


def goal_rows_in_order(rows, goals):
    """Return the well-formed goal IDs in the order the brief lists them."""
    return [cells[0] for cells in rows if cells[0] in goals]


def report(count, findings, folder):
    """Print the check's verdict and return its exit code."""
    if findings:
        print(f"check_backlog: FAIL ({len(findings)} finding(s), {count} item(s) in backlog.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: ok ({count} item(s), every goal covered, every rule enforced) in {folder}")
    return 0


def run_check(path):
    """Check the folder and return (exit code, folder)."""
    folder = folder_of(path)
    if not os.path.isdir(folder):
        stop(f"{path} is not a folder")
    count, findings = check_folder(folder, os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS))
    return report(count, findings, path), folder


def agent_signal():
    """Return the first marker of an agent's shell, as Chock reads it, or None in a person's own terminal."""
    env = os.environ
    if env.get("CHOCK_AGENT_COMMIT", "").strip().lower() not in NOT_AN_AGENT:
        return "CHOCK_AGENT_COMMIT"
    if env.get("CLAUDECODE") == "1":
        return "CLAUDECODE=1"
    if env.get("AI_AGENT", "").strip():
        return "AI_AGENT"
    return None


def approve(path, who):
    """Run the check, then write approval.json with the hash of each file; return the exit code."""
    signal = agent_signal()
    if signal:
        print(f"REFUSED: approve is for a person's own terminal; this shell is an agent's ({signal} is set). "
              "Run it yourself; the folder is yours to approve.")
        return 1
    code, folder = run_check(path)
    if code:
        return code
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    brief = read_text(os.path.join(folder, "brief.md"))
    phase = re.search(r"^-\s.*?\bPhase:\s*(.+?)\s*$", brief, re.MULTILINE)
    record = {"approved_by": who.strip(), "approved_at": datetime.datetime.now().astimezone().isoformat(
        timespec="seconds"), "phase": phase.group(1).strip().strip('"') if phase else "single",
        "files": tracked_files(folder)}
    target = os.path.join(folder, APPROVAL)
    if not os.path.exists(target):
        open(target, "a", encoding="utf-8").close()
    write_atomic(target, json.dumps(record, indent=2) + "\n")
    print(f"approved: {APPROVAL} written in {folder} ({len(record['files'])} file(s) hashed)")
    return 0


def verify(path):
    """Compare the folder with approval.json; return 0 when nothing changed, 1 when something did."""
    folder = folder_of(path)
    target = os.path.join(folder, APPROVAL)
    if not os.path.isfile(target):
        print(f"verify-approval: FAIL\n- {APPROVAL} is missing: the folder has not been approved")
        return 1
    try:
        approved = json.loads(read_text(target))["files"]
        if not isinstance(approved, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        stop(f"{target} is not an approval record (no 'files' hashes)")
    now = tracked_files(folder)
    findings = [f"{name} was approved and is now missing" for name in approved if name not in now]
    findings += [f"{name} was changed after approval" for name in approved
                 if name in now and now[name] != approved[name]]
    findings += [f"{name} was added after approval" for name in now if name not in approved]
    if findings:
        print(f"verify-approval: FAIL ({len(findings)} finding(s))")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"verify-approval: ok ({len(approved)} file(s) match {APPROVAL})")
    return 0


def main(argv=None):
    """Run a command; exit 0 when it passes, 1 when it fails or refuses, 2 when it cannot check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="refuse a project folder with any fault").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    approving = commands.add_parser("approve", help="check, then write approval.json (a person, in their own terminal)")
    approving.add_argument("project", help="the project folder in the specs repo (or its project/ folder)")
    approving.add_argument("--by", required=True, help="the name of the person approving")
    commands.add_parser("verify-approval", help="refuse a folder edited after approval").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    args = parser.parse_args(argv)
    if args.command == "check":
        return run_check(args.project)[0]
    if args.command == "approve":
        return approve(args.project, args.by)
    return verify(args.project)


if __name__ == "__main__":
    sys.exit(main())
