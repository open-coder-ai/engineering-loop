"""Write .run/task-T[nn].md: one task's entry copied word for word from the sealed plan.md, with no model.

With --message it writes the task's commit subject to a file for `git commit -F`, so no command holds its words.
"""
import argparse
import hashlib
import json
import os
import re
import sys

from check_coverage import task_entry
from loop_md import clean_text, console_replace, read_text, stop, write_atomic

MESSAGE = "loop-message.txt"


def sealed(spec_dir, plan_text):
    """Return None when .run/plan-review.json is sealed for this plan.md text, else why it is not."""
    path = os.path.join(spec_dir, ".run", "plan-review.json")
    try:
        held = json.loads(read_text(path)).get("plan_sha256")
    except (OSError, SystemExit, ValueError, AttributeError):
        return f"{path} is missing or not a plan review; the plan is not sealed"
    if held != hashlib.sha256(plan_text.encode()).hexdigest():
        return "plan.md changed after it was sealed; run the plan review again"
    return None


def approach_parts(plan_text, names):
    """Return (the cited Approach sections with their sub-sections, the names the plan lacks)."""
    heads = [(m.start(), m.group(1), m.group(0)) for m in re.finditer(r"(?m)^#{2,4} (\d+(?:\.\d+)*)\b.*$", plan_text)]
    out, missing = [], []
    for name in names:
        starts = [i for i, h in enumerate(heads) if h[1] == name]
        if not starts:
            missing.append(f"Approach section {name}")
            continue
        i = starts[0]
        end = next((h[0] for h in heads[i + 1:] if not h[1].startswith(name + ".")), None)
        out.append(plan_text[heads[i][0]:end].rstrip() if end is not None else plan_text[heads[i][0]:].rstrip())
    return out, missing


def coverage_rows(plan_text, entry):
    """Return (the coverage rows of the requirements the entry names, the requirements with no row)."""
    named = re.search(r"Requirements:\s*([^·\n]*)", "\n".join(entry))
    wanted = re.findall(r"R\d+", named.group(1)) if named else []
    rows = {m.group(1): m.group(0) for m in re.finditer(r"(?m)^\|\s*(R\d+)\s*\|.*$", plan_text)}
    return [rows[r] for r in wanted if r in rows], [f"coverage row {r}" for r in wanted if r not in rows]


def subject(entry, task, feature, tests):
    """Return the commit subject of a task, or of its tests commit, from the task's entry in plan.md."""
    title = re.match(rf"(?i)#+\s*{task}\b[:.\s-]*(.*)$", entry[0].strip())
    title = clean_text(title.group(1)).strip() if title else ""
    if not title:
        stop(f"plan.md gives task {task} no title")
    ident = feature if feature.isdigit() else f"[{feature}]"
    if tests:
        return f"test: {ident} {task} tests: {title}"
    kind = re.search(r"(?m)^-\s*Type:\s*([a-z]+)", "\n".join(entry))
    return f"{kind.group(1) if kind else 'feat'}: {ident} {task} {title}"


def message_path(repo):
    """Return where the message goes: in the repo's .git folder; at its top where .git is a file (a linked worktree),
    since git commit -F may read no file outside the work tree."""
    top = os.path.realpath(repo)
    while not os.path.exists(os.path.join(top, ".git")):
        if os.path.dirname(top) == top:
            stop(f"{repo} is not a git work tree")
        top = os.path.dirname(top)
    held = os.path.join(top, ".git")
    return os.path.join(held if os.path.isdir(held) else top, MESSAGE)


def message(entry, args):
    """Write the message file and print the commit line that reads it."""
    path = message_path(args.repo)
    write_atomic(path, subject(entry, args.task.upper(), args.message, args.tests) + "\n")
    path = path.replace(os.sep, "/")
    print(f"commit message: written to {path}\nRead it with your file tool, then run:\ngit commit -s -F \"{path}\"")
    if os.path.basename(os.path.dirname(path)) != ".git":
        print("It lies in the work tree: add files by name, and delete it after the commit.")


def main(argv=None):
    """Write the extract; exit 0 when written, 1 when the plan is not sealed or has no such task, 2 on bad input."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--task", required=True, help="task ID, for example T01")
    parser.add_argument("--message", metavar="ID", help="write the commit message instead; ID is the subject's [nnn]")
    parser.add_argument("--tests", action="store_true", help="with --message: the tests commit ('tests:' marker)")
    parser.add_argument("--repo", default=".", help="with --message: the production repo (default: current folder)")
    args = parser.parse_args(argv)
    try:
        plan_text = read_text(os.path.join(args.spec_dir, "plan.md"))
    except OSError:
        stop(f"{os.path.join(args.spec_dir, 'plan.md')} cannot be read")
    why = sealed(args.spec_dir, plan_text)
    if why:
        print(f"task extract: REFUSED ({why})")
        return 1
    entry = task_entry(plan_text, args.task)
    if not entry:
        print(f"task extract: REFUSED (plan.md has no task {args.task.upper()}; the extract says unknown)")
        return 1
    if args.message:
        message(entry, args)
        return 0
    cited = re.search(r"Approach sections:\s*\[?([^\]·\n]*)", "\n".join(entry))
    names = [n for n in re.findall(r"\d+(?:\.\d+)*", cited.group(1))] if cited else []
    sections, gone = approach_parts(plan_text, names)
    rows, nocover = coverage_rows(plan_text, entry)
    body = [*entry, "", "## Approach sections", *(sections or ["none"]), "", "## Coverage rows", *(rows or ["unknown"]),
            "", "## Missing", *((gone + nocover) or ["none"])]
    target = os.path.join(args.spec_dir, ".run", f"task-{args.task.upper()}.md")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    write_atomic(target, "\n".join(body) + "\n")
    print(f"task extract: wrote {target} ({len(entry)} lines from plan.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
