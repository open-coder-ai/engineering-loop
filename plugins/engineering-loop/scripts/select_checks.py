"""Pick the check packs for a task from what its plan says it touches, and from what its diff really touches."""
import argparse
import json
import os
import re
import subprocess
import sys

from check_sizing import changed_files, matches, parse_block, sizing_line
from loop_md import read_text, stop

HERE = os.path.dirname(os.path.abspath(__file__))
AREAS_FILE = os.path.join(HERE, "check_areas.json")
PACKS = os.path.normpath(os.path.join(HERE, "..", "skills", "rules", "checks"))
OWN_SESSION = ("security", "dependencies")
TASK = re.compile(r"^### (T\d+)\b", re.MULTILINE)


def load_areas(path):
    """Return the areas file: per area, the path patterns, content signals and sizing flag that select it."""
    try:
        return json.loads(read_text(path))
    except ValueError as error:
        stop(f"{path} is not valid JSON: {error}")


def areas_of_files(areas, files):
    """Return {area: the first file that selects it} for a list of paths."""
    found = {}
    for name, area in areas.items():
        hit = next((path for path in files if matches(path, area["paths"])), None)
        if hit:
            found[name] = hit
    return found


def areas_of_plan(areas, plan_text, task):
    """Return {area: why} for a task, from its sizing block's flags and the files it declares."""
    block = parse_block(sizing_line(plan_text, task))
    found = {name: f"declared file {path}" for name, path in areas_of_files(areas, block["files"]).items()}
    for name, area in areas.items():
        if area.get("sizing") and block[area["sizing"]]:
            found.setdefault(name, f"sizing block says {area['sizing'].replace('_', ' ')}: yes")
    return found


def added_lines(repo, base, head, files):
    """Return (path, line) for every line the diff adds, reading new untracked files whole."""
    revisions = [base, head] if head else [base]
    result = subprocess.run(
        ["git", "-C", repo, "diff", "-U0", "--no-renames", *revisions], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        stop(f"git diff: {result.stderr.strip()}")
    lines, path, seen = [], None, set()
    for line in result.stdout.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
            seen.add(path)
        elif line.startswith("+") and not line.startswith("+++") and path:
            lines.append((path, line[1:]))
    for name in files:
        if name not in seen:
            try:
                with open(os.path.join(repo, name), encoding="utf-8", errors="replace") as handle:
                    lines += [(name, text.rstrip("\n")) for text in handle]
            except OSError:
                continue
    return lines


def areas_of_diff(areas, repo, base, head):
    """Return {area: why} for the real diff, from changed paths and from signals in the lines it adds."""
    files = changed_files(repo, base, head)
    found = {name: f"changed file {path}" for name, path in areas_of_files(areas, files).items()}
    lines = added_lines(repo, base, head, files)
    for name, area in areas.items():
        if name in found or not area["signals"]:
            continue
        pattern = re.compile("|".join(area["signals"]), re.IGNORECASE)
        hit = next(((path, text) for path, text in lines if pattern.search(text)), None)
        if hit:
            found[name] = f"{hit[0]} adds: {hit[1].strip()[:80]}"
    return found


def report(title, found):
    """Print the areas, why each was picked, the pack files to hand to the agents, and whether a separate review runs."""
    print(f"{title}: {', '.join(sorted(found)) or 'none'}")
    for name in sorted(found):
        print(f"- {name}: {found[name]}")
        print(f"  pack: {os.path.join(PACKS, name + '.md')}")
    own = sorted(set(found) & set(OWN_SESSION))
    print(f"security reviewer agent: {'yes (' + ', '.join(own) + ')' if own else 'no'}")


def plan(args):
    """Print the areas each task (or one task) declares."""
    areas, text = load_areas(args.areas), read_text(args.plan)
    tasks = [args.task] if args.task else TASK.findall(text)
    if not tasks:
        stop("plan.md has no tasks (### T01: ...)")
    for task in tasks:
        report(f"checks {task} (plan)", areas_of_plan(areas, text, task))
    return 0


def diff(args):
    """Print the areas the real diff touches; exit 1 when it touches one the task's plan did not declare."""
    areas = load_areas(args.areas)
    found = areas_of_diff(areas, args.repo, args.base, args.head)
    report("checks (diff)", found)
    if not (args.plan and args.task):
        return 0
    declared = areas_of_plan(areas, read_text(args.plan), args.task)
    undeclared = sorted(set(found) - set(declared))
    if undeclared:
        print(f"UNDECLARED by the plan for {args.task}: {', '.join(undeclared)}")
        return 1
    return 0


def main(argv=None):
    """Run plan or diff; exit 0 when done, 1 when the diff touches an undeclared area, 2 when it could not check."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pln = commands.add_parser("plan", help="the areas a plan's tasks declare")
    pln.add_argument("plan", help="path to plan.md")
    pln.add_argument("--task", help="one task ID, for example T01 (default: every task)")
    pln.set_defaults(run=plan)
    dif = commands.add_parser("diff", help="the areas a task's real diff touches")
    dif.add_argument("--base", required=True, help="the commit the task started from")
    dif.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    dif.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    dif.add_argument("--plan", help="with --task: also compare with what the plan declared")
    dif.add_argument("--task", help="task ID, for example T01")
    dif.set_defaults(run=diff)
    for sub in (pln, dif):
        sub.add_argument("--areas", default=AREAS_FILE, help="JSON file of path patterns and signals per area")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
