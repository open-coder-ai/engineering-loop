"""Pick the check packs for a task from what its plan says it touches, and from what its diff really touches."""
import argparse
import json
import os
import re
import subprocess
import sys

import loop_paths
import check_sizing
from check_sizing import changed_files, parse_block, sizing_line, task_id
from loop_md import console_replace, read_text, stop

HERE = os.path.dirname(os.path.abspath(__file__))
AREAS_FILE = os.path.join(HERE, "check_areas.json")
PACKS = os.path.normpath(os.path.join(HERE, "..", "skills", "rules", "checks"))
OWN_SESSION = ("security", "dependencies")
SENSITIVE = re.compile(r"^\s*-\s*Sensitive paths:\s*(.*)$", re.MULTILINE)
SENSITIVE_AREA = "security"
HEADER = re.compile(r"^<!--\s*area:\s*(\{.*\})\s*-->$")
SIZING_FLAGS = ("public_interface", "data_or_migration", "config_or_ci")
SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")


def load_areas(path, packs=None):
    """Return the areas file, plus the project's own check packs when a folder of them is given."""
    try:
        areas = json.loads(read_text(path))
    except ValueError as error:
        stop(f"{path} is not valid JSON: {error}")
    return {**areas, **load_packs(packs, areas)} if packs else areas


def pack_header(path):
    """Return the area entry in a pack's first line, `<!-- area: {...} -->`; stop with a line naming a bad pack."""
    first = (read_text(path).lstrip("\ufeff").splitlines() or [""])[0]
    found = HEADER.match(first.strip())
    if not found:
        stop(f"check pack {path}: the first line must be `<!-- area: {{\"paths\": [...], \"signals\": [...]}} -->`")
    try:
        entry = json.loads(found.group(1))
    except ValueError as error:
        stop(f"check pack {path}: the header is not valid JSON: {error}")
    if not isinstance(entry, dict) or set(entry) - {"paths", "signals", "sizing"}:
        stop(f"check pack {path}: the header holds only paths, signals and sizing")
    for key in ("paths", "signals"):
        value = entry.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            stop(f"check pack {path}: {key} must be a list of non-empty strings")
    if not entry.get("paths") and not entry.get("signals"):
        stop(f"check pack {path}: the header names no path and no signal, so it could never be selected")
    for signal in entry.get("signals", []):
        try:
            re.compile(signal)
        except re.error as error:
            stop(f"check pack {path}: the signal {signal!r} is not a regular expression: {error}")
    if "sizing" in entry and entry["sizing"] not in SIZING_FLAGS:
        stop(f"check pack {path}: sizing must be one of {', '.join(sorted(SIZING_FLAGS))}")
    return {"sizing": entry.get("sizing"), "paths": entry.get("paths", []), "signals": entry.get("signals", [])}


def load_packs(folder, built_in):
    """Return {name: area entry} for every pack in the project's checks folder; a built-in's name is refused.

    A symbolic link is no pack; a name that differs from a built-in's only in letter case is that built-in's.
    """
    found, taken = {}, {name.lower() for name in built_in}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.endswith(".md") or os.path.islink(path) or not os.path.isfile(path):
            continue
        if name[:-3].lower() in taken:
            stop(f"check pack {path}: {name[:-3]} is a built-in area; name the pack differently")
        found[name[:-3]] = {**pack_header(path), "pack": path}
    return found


def matches(path, patterns):
    """Say whether a path matches an area or sensitive pattern, case folded: a renamed folder keeps its area."""
    return check_sizing.matches(path.casefold(), [pattern.casefold() for pattern in patterns])


def split_checks(paths, split, feature):
    """Return the folder of one split's check packs in a layout-2 project, None when no split has any.

    The split is the one named, the feature's, or the only one with a checks/ folder; two such folders and no name is
    refused, because choosing one would leave the other split's packs out without a word.
    """
    splits = loop_paths.split_dirs(paths)
    if feature:
        try:
            found = loop_paths.feature_dir(paths, feature)
        except loop_paths.NotSet as error:
            stop(str(error))
        if found is None:
            stop(f"there is no feature {feature} in {paths['folder']}")
        split = os.path.basename(os.path.dirname(found))
    if split:
        if split not in splits:
            stop(f"there is no split {split} in {paths['folder']}")
        folder = os.path.join(splits[split], "checks")
        return folder if os.path.isdir(folder) else None
    holding = [name for name, folder in splits.items() if os.path.isdir(os.path.join(folder, "checks"))]
    if len(holding) > 1:
        stop(f"splits {', '.join(holding)} each hold check packs; name one with --split or --feature")
    return os.path.join(splits[holding[0]], "checks") if holding else None


def project_checks(repo, given, split=None, feature=None):
    """Return the folder of the project's check packs: the one given, else the project folder's, None when none."""
    if given:
        if not os.path.isdir(given):
            stop(f"{given} is not a folder")
        return given
    try:
        paths = loop_paths.resolve(repo)
        if paths.get("layout") == 2:
            return split_checks(paths, split, feature)
        folder = os.path.join(paths["folder"], "project", "checks")
    except loop_paths.NotSet:
        return None
    return folder if os.path.isdir(folder) else None


def areas_of_files(areas, files):
    """Return {area: the first file that selects it} for a list of paths."""
    found = {}
    for name, area in areas.items():
        hit = next((path for path in files if matches(path, area["paths"])), None)
        if hit:
            found[name] = hit
    return found


def sensitive_paths(repo, settings):
    """Return the owner's sensitive path patterns from the settings file; none when there is no file or no line."""
    if settings is None:
        try:
            settings = loop_paths.resolve(repo)["settings"]
        except loop_paths.NotSet:
            return []
    if not os.path.exists(settings):
        return []
    found = SENSITIVE.search(read_text(settings))
    if not found:
        return []
    value = re.sub(r"<!--.*?-->", "", found.group(1)).strip().strip("[]")
    patterns = [item.strip(" `") for item in value.split(",")]
    return [item for item in patterns if item and item.lower() != "none"]


def mark_sensitive(found, files, sensitive):
    """Select the security area, with its reason, when a file is one the owner listed as sensitive."""
    hit = next((path for path in files if matches(path, sensitive)), None)
    if hit:
        found[SENSITIVE_AREA] = f"sensitive path (settings file): {hit}"


def declared_checks(plan_text, task):
    """Return the area names on the task's `Checks:` line, lower-cased; none for `none` or a placeholder."""
    inside, names = False, []
    for line in plan_text.splitlines():
        if re.match(r"^ {0,3}#{1,3}(?:[ \t]|$)", line):
            inside = task_id(line) == task.upper()
        elif inside and (found := re.search(r"Checks:[ \t]*([^·\n]*)", line)):
            names += [item.strip(" `[]").lower() for item in found.group(1).split("<!--")[0].split(",")]
    return [name for name in names if name and name != "none" and not name.startswith("areas")]


def areas_of_plan(areas, plan_text, task, sensitive=()):
    """Return {area: why} for a task, from its sizing block's flags, the files it declares and its `Checks:` line."""
    block = parse_block(sizing_line(plan_text, task))
    found = {name: f"declared file {path}" for name, path in areas_of_files(areas, block["files"]).items()}
    for name, area in areas.items():
        if area.get("sizing") and block[area["sizing"]]:
            found.setdefault(name, f"sizing block says {area['sizing'].replace('_', ' ')}: yes")
    mark_sensitive(found, block["files"], sensitive)
    for name in declared_checks(plan_text, task):
        if name in areas:
            found.setdefault(name, "declared in Checks:")
    return found


ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def unquote(text):
    """Return a path git quoted in C style ("a/tab\\there", "\\303\\251"): escapes and octal bytes resolved."""
    body, data, index = text[1:-1] if text.endswith('"') and len(text) > 1 else text[1:], bytearray(), 0
    while index < len(body):
        if body[index] != "\\" or index + 1 >= len(body):
            data += body[index].encode("utf-8", "surrogateescape")
            index += 1
            continue
        octal = re.match(r"[0-7]{1,3}", body[index + 1:])
        if octal:
            data.append(int(octal.group(), 8) & 255)
            index += 1 + len(octal.group())
        else:
            data += bytes([ESCAPES[body[index + 1]]]) if body[index + 1] in ESCAPES else body[index + 1].encode()
            index += 2
    return data.decode("utf-8", "replace")


def header_path(text, prefix):
    """Return the path a --- or +++ header names without its a/ or b/ prefix; None for /dev/null or another name."""
    name = unquote(text) if text.startswith('"') else text.rstrip("\t")
    return name[len(prefix):] if name.startswith(prefix) else None


def changed_lines(repo, base, head, files):
    """Return (path, 'adds' or 'removes', line) for every line the diff changes, reading new untracked files whole."""
    revisions = [base, head] if head else [base]
    result = subprocess.run(
        ["git", "-c", "core.quotepath=off", "-C", repo, "diff", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/",
         "-U0", "--no-renames", *revisions],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        stop(f"git diff: {result.stderr.strip()}")
    lines, old, new, seen, header = [], None, None, set(), False
    for line in result.stdout.split("\n"):
        line = line.removesuffix("\r")
        if line.startswith("diff --git "):
            old, new, header = None, None, True
        elif header and line.startswith("--- "):
            old = header_path(line[4:], "a/")
        elif header and line.startswith("+++ "):
            new = header_path(line[4:], "b/")
            seen.update(path for path in (old, new) if path)
        elif header and line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and new:
            lines.append((new, "adds", line[1:]))
        elif not header and line.startswith("-") and old:
            lines.append((old, "removes", line[1:]))
    for name in files:
        if name not in seen:
            try:
                with open(os.path.join(repo, name), encoding="utf-8", errors="replace") as handle:
                    lines += [(name, "adds", text.rstrip("\n")) for text in handle]
            except OSError:
                continue
    return lines


def areas_of_diff(areas, repo, base, head, sensitive=()):
    """Return {area: why} for the real diff: changed paths, signals in lines it adds or removes, sensitive paths."""
    files = changed_files(repo, base, head)
    found = {name: f"changed file {path}" for name, path in areas_of_files(areas, files).items()}
    docs = areas.get("docs", {}).get("paths", [])
    lines = [item for item in changed_lines(repo, base, head, files) if not matches(item[0], docs)]
    for name, area in areas.items():
        if name in found or not area["signals"]:
            continue
        pattern = re.compile("|".join(area["signals"]), re.IGNORECASE)
        hit = next((item for item in lines if pattern.search(item[2])), None)
        if hit:
            found[name] = f"{hit[0]} {hit[1]}: {hit[2].strip()[:80]}"
    mark_sensitive(found, files, sensitive)
    return found


def pack_section(path, name):
    """Return the text under a pack's `## name` heading, or None when the pack has no such section."""
    parts = re.split(r"^## (.+?)\s*$", read_text(path), flags=re.MULTILINE)
    for heading, body in zip(parts[1::2], parts[2::2]):
        if heading == name:
            return body.strip("\n")
    return None


def print_section(name, path, section):
    """Print one pack's section under a line naming the pack, its path and the section."""
    body = pack_section(path, section)
    print(f"{name} pack, {section} section ({path}):")
    print(body if body is not None else f"(this pack has no {section} section: read the file)")


def report(title, found, areas, sections=None, only=None):
    """Print the areas, why each was picked, the pack files for the agents, and whether a security review runs.

    With `sections`, each pack's text of those sections follows its path, for the agent that applies it; `only`
    limits that text to the named areas (the security reviewer agent reads two packs, not all the task's).
    """
    print(f"{title}: {', '.join(sorted(found)) or 'none'}")
    for name in sorted(found):
        print(f"- {name}: {found[name]}")
        path = areas.get(name, {}).get("pack") or os.path.join(PACKS, name + ".md")
        print(f"  pack: {path}")
        if sections and (not only or name in only):
            for section in sections:
                print_section(name, path, section)
    own = sorted(set(found) & set(OWN_SESSION))
    print(f"security reviewer agent: {'yes (' + ', '.join(own) + ')' if own else 'no'}")


def plan(args):
    """Print the areas each task (or one task) declares."""
    packs = project_checks(args.repo, args.project_checks, args.split, args.feature)
    areas, text = load_areas(args.areas, packs), read_text(args.plan)
    only(args, areas)
    sensitive = sensitive_paths(args.repo, args.settings)
    tasks = [args.task] if args.task else list(dict.fromkeys(filter(None, map(task_id, text.splitlines()))))
    if not tasks:
        stop("plan.md has no tasks (### T01: ...)")
    for task in tasks:
        report(f"checks {task} (plan)", areas_of_plan(areas, text, task, sensitive), areas, args.section,
               only(args, areas))
    return 0


def only(args, areas):
    """Return the set of areas named by --only, or None for every selected area; stop on a misuse."""
    if not args.only:
        return None
    if not args.section:
        stop("--only limits what --section prints: give --section too")
    names = {name.strip() for name in args.only.split(",") if name.strip()}
    unknown = sorted(names - set(areas))
    if unknown:
        stop(f"--only names no known area: {', '.join(unknown)} (areas: {', '.join(sorted(areas))})")
    return names


def packs(args):
    """Print one section of every pack: the planner agent's hand-over, all areas, nothing else."""
    areas = load_areas(args.areas, project_checks(args.repo, args.project_checks, args.split, args.feature))
    for name in sorted(areas):
        print_section(name, areas[name].get("pack") or os.path.join(PACKS, name + ".md"), args.section)
    return 0


def diff(args):
    """Print the areas the real diff touches; exit 1 when it touches one the task's plan did not declare."""
    areas = load_areas(args.areas, project_checks(args.repo, args.project_checks, args.split, args.feature))
    sensitive = sensitive_paths(args.repo, args.settings)
    chosen = only(args, areas)
    found = areas_of_diff(areas, args.repo, args.base, args.head, sensitive)
    report("checks (diff)", found, areas, args.section, chosen)
    if not (args.plan and args.task):
        return 0
    declared = areas_of_plan(areas, read_text(args.plan), args.task, sensitive)
    undeclared = sorted(set(found) - set(declared))
    if undeclared:
        print(f"UNDECLARED by the plan for {args.task}: {', '.join(undeclared)}")
        return 1
    return 0


def main(argv=None):
    """Run plan or diff; exit 0 when done, 1 when the diff touches an undeclared area, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pln = commands.add_parser("plan", help="the areas a plan's tasks declare")
    pln.add_argument("plan", help="path to plan.md")
    pln.add_argument("--task", help="one task ID, for example T01 (default: every task)")
    pln.set_defaults(run=plan)
    dif = commands.add_parser("diff", help="the areas a task's real diff touches")
    dif.add_argument("--base", required=True, help="the commit the task started from")
    dif.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    dif.add_argument("--plan", help="with --task: also compare with what the plan declared")
    dif.add_argument("--task", help="task ID, for example T01")
    dif.set_defaults(run=diff)
    pks = commands.add_parser("packs", help="one section of every pack, for the planner agent")
    pks.add_argument("--section", required=True, choices=SECTIONS, help="the section to print")
    pks.set_defaults(run=packs)
    for sub in (pln, dif):
        sub.add_argument("--section", choices=SECTIONS, action="append",
                         help="also print this section of each pack, for the agent that applies it (Plan, Tests, "
                              "Code, Review or Verify); give it twice for two sections")
        sub.add_argument("--only", help="with --section: only for these areas, for example security,dependencies")
    for sub in (pln, dif, pks):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
        sub.add_argument("--areas", default=AREAS_FILE, help="JSON file of path patterns and signals per area")
        sub.add_argument("--project-checks", help="the project's check packs (default: project/checks/ in the project "
                                                  "folder, when there is one)")
        sub.add_argument("--split", help="layout 2: the split whose checks/ holds the packs (default: the only one)")
        sub.add_argument("--feature", help="layout 2: the feature whose split's checks/ holds the packs")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
