"""Pick the check packs for a task from what its plan says it touches, and from what its diff really touches."""
import argparse
import contextlib
import io
import os
import re
import sys

import check_dependencies
import loop_folder
from check_sizing import changed_files, task_id
from loop_md import console_replace, shown, stop, write_atomic
from select_checks_areas import (
    SENSITIVE_AREA,
    areas_of_diff,
    areas_of_plan,
    load_areas,
    project_checks,
    sensitive_paths,
)
from select_checks_diff import (  # noqa: F401 - names callers import from here
    bounded_git,
    diff_text,
)
from select_checks_read import (  # noqa: F401
    MAX_BYTES,
    ROOTS,
    NotRead,
    read_capped,
    read_text,
)

HERE = os.path.dirname(os.path.abspath(__file__))
AREAS_FILE = os.path.join(HERE, "check_areas.json")
PACKS = os.path.normpath(os.path.join(HERE, "..", "skills", "rules", "checks"))
OWN_SESSION = ("security", "dependencies")
SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")
MAX_FINDINGS_SHOWN = 50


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
    with held_back():
        print(shown(f"{name} pack, {section} section ({path}):"))
        print(body if body is not None else f"(this pack has no {section} section: read the file)")


def out_file(path):
    """Return the --out path; stop unless its name is handed-*.md: this program writes over no other file."""
    if not re.fullmatch(r"handed-[A-Za-z0-9._-]+\.md", os.path.basename(path)):
        stop("--out takes a file named handed-<something>.md")
    return path


class Kept(io.StringIO):
    """The whole output, for --out; what is printed beside it leaves the packs' sections out."""

    def __init__(self, shows):
        super().__init__()
        self.shows, self.quiet = shows, False

    def write(self, text):
        if not self.quiet:
            self.shows.write(text)
        return super().write(text)


def run(args):
    """Run the subcommand; with --out, keep its whole output in that file and print it without the sections."""
    if not args.out:
        return args.run(args)
    target = out_file(args.out)
    kept = Kept(sys.stdout)
    with contextlib.redirect_stdout(kept):
        code = args.run(args)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    write_atomic(target, kept.getvalue())
    print(shown(f"sections written to {target}: name this file in the agent's prompt"))
    return code


@contextlib.contextmanager
def held_back():
    """With --out, keep what is written inside out of what is printed."""
    was = getattr(sys.stdout, "quiet", None)
    if was is not None:
        sys.stdout.quiet = True
    try:
        yield
    finally:
        if was is not None:
            sys.stdout.quiet = was


def report(title, found, areas, sections=None, only=None):
    """Print the areas, why each was picked, the pack files for the agents, and whether a security review runs.

    With `sections`, each pack's text of those sections follows its path, for the agent that applies it; `only`
    limits that text to the named areas (the security reviewer agent reads two packs, not all the task's).
    """
    print(shown(f"{title}: {', '.join(sorted(found)) or 'none'}"))
    for name in sorted(found):
        print(shown(f"- {name}: {found[name]}"))
        path = areas.get(name, {}).get("pack") or os.path.join(PACKS, name + ".md")
        print(shown(f"  pack: {path}"))
        if sections and (not only or name in only):
            for section in sections:
                print_section(name, path, section)
    own = sorted(set(found) & set(OWN_SESSION))
    print(f"security reviewer agent: {'yes (' + ', '.join(own) + ')' if own else 'no'}")


def plan(args):
    """Print the areas each task (or one task) declares."""
    packs = project_checks(args.repo, args.project_checks, args.split, args.feature)
    areas, text = load_areas(args.areas, packs), read_text(args.plan, explicit=True)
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
    """Print the areas the real diff touches; exit 1 when it touches one the task's plan did not declare.
    """
    areas = load_areas(args.areas, project_checks(args.repo, args.project_checks, args.split, args.feature))
    sensitive = sensitive_paths(args.repo, args.settings)
    chosen = only(args, areas)
    found = areas_of_diff(areas, args.repo, args.base, args.head, sensitive)
    if not (args.plan and args.task):
        report("checks (diff)", found, areas, args.section, chosen)
        return 0
    plan_text = read_text(args.plan, explicit=True)
    declared = areas_of_plan(areas, plan_text, args.task, sensitive)
    undeclared = sorted(set(found) - set(declared))
    kept = sorted(set(declared) - set(found))
    union = {**found, **{name: f"kept from the plan ({declared[name]})" for name in kept}}
    report("checks (diff)", union, areas, args.section, chosen)
    for name in kept:
        print(shown(f"kept {name}: the plan for {args.task} names it ({declared[name]}); "
                    "the diff selector did not pick it"))
    files = changed_files(args.repo, args.base, args.head)
    if loop_folder.mode(args.repo):
        packages, checked, notes = [], [], []
        why = "compared with git only; this folder is in folder mode, so no added package was listed"
        cannot = [("(dependency manifests)", why)]
    else:
        packages, cannot, checked, notes = check_dependencies.check_manifests(args.repo, args.base, args.head, files)
    for note in notes[:MAX_FINDINGS_SHOWN]:
        print(shown(f"not checked: {note}"))
    if len(notes) > MAX_FINDINGS_SHOWN:
        print(f"not checked: {len(notes) - MAX_FINDINGS_SHOWN} more notes not shown")
    if checked and not cannot:
        print(shown(f"checked: {', '.join(checked)}: read for added packages"))
    for path, name in packages[:MAX_FINDINGS_SHOWN]:
        print(shown(f"added dependency in {path}: {name[:200]}"))
    if len(packages) > MAX_FINDINGS_SHOWN:
        print(f"added dependency: {len(packages) - MAX_FINDINGS_SHOWN} more packages not shown "
              f"(first {MAX_FINDINGS_SHOWN} listed, {len(packages)} in all)")
    for path, reason in cannot:
        print(shown(f"dependency check CANNOT CHECK {path}: {reason}"))
    if undeclared:
        print(f"UNDECLARED by the plan for {args.task}: {', '.join(undeclared)}")
    if cannot:
        return 2
    return 1 if undeclared else 0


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
        sub.add_argument("--out", help="write the output, the sections with it, to this handed-*.md file")
        sub.add_argument("--settings", help="the project's settings file (default: found through loop_paths.py)")
        sub.add_argument("--areas", default=AREAS_FILE, help="JSON file of path patterns and signals per area")
        sub.add_argument("--project-checks", help="the project's check packs (default: project/checks/ in the project "
                                                  "folder, when there is one)")
        sub.add_argument("--split", help="layout 2: the split whose checks/ holds the packs (default: the only one)")
        sub.add_argument("--feature", help="layout 2: the feature whose split's checks/ holds the packs")
    args = parser.parse_args(argv)
    ROOTS.append(os.path.realpath(args.repo))
    try:
        return run(args)
    except Exception as error:  # noqa: BLE001 - exit 1 is UNDECLARED, so a checker bug must exit 2
        print(shown(f"CANNOT CHECK: unexpected {type(error).__name__}: {error}"))
        return 2


if __name__ == "__main__":
    sys.exit(main())
