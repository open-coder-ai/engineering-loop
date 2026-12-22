"""Write .run/task-T[nn].md: one task's entry copied word for word from the sealed plan.md, with no model."""
import argparse
import hashlib
import json
import os
import re
import sys

import quick_record
from check_coverage import task_entry
from loop_md import console_replace, read_text, stop, write_atomic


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


def main(argv=None):
    """Write the extract; exit 0 when written, 1 when the plan is not sealed or has no such task, 2 on bad input."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--task", required=True, help="task ID, for example T01")
    args = parser.parse_args(argv)
    try:
        plan_text = read_text(os.path.join(args.spec_dir, "plan.md"))
    except OSError:
        stop(f"{os.path.join(args.spec_dir, 'plan.md')} cannot be read")
    why = sealed(args.spec_dir, plan_text)
    if why and quick_record.is_quick(args.spec_dir):  # the quick path seals the critic's review, not a plan review
        why = "; ".join(quick_record.approval_findings(args.spec_dir)) or None
    if why:
        print(f"task extract: REFUSED ({why})")
        return 1
    entry = task_entry(plan_text, args.task)
    if not entry:
        print(f"task extract: REFUSED (plan.md has no task {args.task.upper()}; the extract says unknown)")
        return 1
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
