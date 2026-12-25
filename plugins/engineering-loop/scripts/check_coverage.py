"""Check that every requirement in spec.md is covered in plan.md and verified in verify.md."""
import argparse
import hashlib
import json
import os
import re
import sys

import loop_folder
import verify_record
import check_fix_tasks
import check_size
from check_sizing import task_id
from loop_md import (clean_text, console_replace, copies_wording, malformed_ids, read_text, requirement_rows, section,
                     stop, table_rows)

MAX_RANGE = 500  # a Requirements range wider than this is a finding, not expanded


def duplicates(rows):
    """Return the requirement IDs that appear more than once, in first-seen order."""
    seen, repeated = set(), []
    for req_id, _ in rows:
        if req_id in seen and req_id not in repeated:
            repeated.append(req_id)
        seen.add(req_id)
    return repeated


def compare(spec_rows, other_rows, name, other_cells=()):
    """Return the findings for one file's requirement table against the spec's: IDs only, never the wording."""
    findings = [f"{name}: {req_id} appears more than once" for req_id in duplicates(other_rows)]
    other = {req_id for req_id, _ in other_rows}
    for req_id, wording in spec_rows:
        if req_id not in other:
            findings.append(f"{name}: {req_id} is missing")
    spec_ids = {req_id for req_id, _ in spec_rows}
    findings += [f"{name}: {req_id} is not a requirement in the spec" for req_id in dict.fromkeys(other)
                 if req_id not in spec_ids]
    spec_wording = dict(spec_rows)
    findings += [f"{name}: {cells[0]} copies the spec's wording; name a requirement by its ID only"
                 for cells in other_cells if cells[0] in spec_wording and copies_wording(spec_wording[cells[0]], cells)]
    return findings


def entry_field(text, name):
    """Return the text after 'name:' on a task entry's lines up to the next '·' or line end, or None."""
    found = re.search(rf"{name}:[ \t]*([^·\n]*)", text)
    return found.group(1).strip() if found else None


def listed(value):
    """Return the items of a comma list with brackets and backticks stripped; empty for 'none' or a placeholder."""
    items = [item.strip(" `[]") for item in (value or "").split(",")]
    return [item for item in items if item and item.lower() != "none" and not item.startswith("paths")]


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



def shown(text):
    """Return untrusted text with control characters, comment openers, emphasis and table bars made harmless."""
    return clean_text(text).replace("**", "").replace("__", "").replace("<!--", "< !--").replace("|", "\\|")


def task_findings(plan_text):
    """Return the findings of the plan's requirement IDs and test-file owners: what stays code at the plan stage.

    The plan reviewer agent reads the rest of each task's entry (plan-reviewer-agent.md).
    """
    ids = list(dict.fromkeys(task for task in map(task_id, section(plan_text, "Tasks")) if task))
    known = [cells[0] for cells in table_rows(section(plan_text, "Requirement coverage"))]
    findings, named, owner = [], set(), {}
    for task in ids:
        text = "\n".join(task_entry(plan_text, task))
        cited, wide = cited_ids(entry_field(text, "Requirements"))
        findings += [f"{task}: {span_finding(span)}" for span in wide]
        if not cited and not wide:
            findings.append(f"{task}: no requirement named (Requirements: R1, R2, ...; every task serves one)")
        findings += [f"{task}: Requirements names {ref}, which is not in the coverage table"
                     for ref in cited if ref not in known]
        named.update(cited)
        for path in listed((entry_field(text, "Test files") or "").strip(" `[]")):
            if owner.setdefault(path, task) != task:
                findings.append(f"{task}: test file {path} is also {owner[path]}'s (a shared file changes a hash)")
    return findings + [f"{req_id}: no task names it (add it to a task's Requirements:)"
                       for req_id in dict.fromkeys(known) if req_id not in named]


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
    plan_text = read_text(os.path.join(spec_dir, "plan.md"))
    plan_rows = requirement_rows(plan_text, "Requirement coverage")
    findings += compare(spec_rows, plan_rows, "plan.md", table_rows(section(plan_text, "Requirement coverage")))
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


NOT_REVIEWED = "the plan reviewer has not reviewed this plan"


def seal(spec_dir):
    """Bind .run/plan-review.json to the plan.md it was written for: add the plan's sha256 to the review."""
    path = os.path.join(spec_dir, ".run", "plan-review.json")
    try:
        review = json.loads(read_text(path))
        review["plan_sha256"] = hashlib.sha256(read_text(os.path.join(spec_dir, "plan.md")).encode()).hexdigest()
    except (ValueError, TypeError, RecursionError):
        stop(f"{path} is not a plan review; nothing was sealed")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(review, handle)


def review_findings(spec_dir, plan_text):
    """Return the plan reviewer agent's findings from .run/plan-review.json: it can add findings, never clear one.

    A plan with no review, or a review sealed for other plan text, is refused.
    """
    path = os.path.join(spec_dir, ".run", "plan-review.json")
    if not os.path.exists(path):
        return [NOT_REVIEWED]
    try:
        review = json.loads(read_text(path))
        listed = [task["id"].upper() for task in review["tasks"]]
        said = [shown(f"{item['where']}: {item['text']}") for item in review["findings"]]
        if review["verdict"] not in ("ok", "gaps"):
            raise ValueError("verdict is ok or gaps")
        if review.get("plan_sha256") != hashlib.sha256(plan_text.encode()).hexdigest():
            return [NOT_REVIEWED]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        return [f"{path} is not a plan review ({type(error).__name__}: {shown(error)})"]
    missing = [f"the plan review does not list task {task}" for task in map(task_id, section(plan_text, "Tasks"))
               if task and task not in listed]
    liar = ["the plan review says ok but lists findings"] if said and review["verdict"] == "ok" else []
    if said:
        return missing + said + liar
    import agent_seal_review  # here: only a clean review needs the seal
    why = agent_seal_review.plan_refusal(spec_dir)
    return missing + ([f"{NOT_REVIEWED} ({why}); start the plan reviewer again"] if why else [])


def size_check(spec_dir, plan_text):
    """Return (findings, class, fix tasks) of the Size line against the plan's tasks; None when the spec has no Size."""
    spec_text = read_text(os.path.join(spec_dir, "spec.md"))
    fixes = check_size.fix_tasks(spec_dir, spec_text, plan_text)
    return (*check_size.findings(spec_text, plan_text, fixes)[:2], fixes) if section(spec_text, "Size") else None


def main(argv=None):
    """Run the check; exit 0 when covered, 1 when not, 2 when the files cannot be read."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument(
        "--stage",
        choices=("spec", "plan", "verify"),
        default="verify",
        help="spec: the Size line against spec.md only; plan: spec.md against plan.md only; verify (default): "
             "verify.md as well",
    )
    parser.add_argument("--seal", action="store_true",
                        help="after the plan reviewer agent returns: bind its .run/plan-review.json to this plan.md")
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    if args.seal:
        seal(args.spec_dir)
        return 0
    if args.stage == "spec":
        return check_size.main([args.spec_dir, "--stage", "spec"])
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
    plan_path = os.path.join(args.spec_dir, "plan.md")
    if args.stage == "plan" and os.path.exists(plan_path):
        plan_text = read_text(plan_path)
        sized = size_check(args.spec_dir, plan_text)
        findings += task_findings(plan_text) + review_findings(args.spec_dir, plan_text) + (sized[0] if sized else [])
    files = "plan.md" if args.stage == "plan" else "plan.md and verify.md"
    if findings:
        print(f"coverage: fail ({len(findings)} finding(s), {count} requirement(s) in spec.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"coverage: pass ({count} requirement(s) in spec.md, all in {files})")
    if args.stage == "plan":
        print("plan tasks: pass (requirement IDs and test-file owners)")
        print("size: not checked (spec.md has no Size section)" if sized is None else f"size: pass ({sized[1]})")
        if sized:
            print(*[f"fix task {task}: {why}; not counted in the Size line" for task, why in sized[2].items()],
                  *check_size.report(sized[1], plan_text), sep="\n")
            check_fix_tasks.keep(args.spec_dir, sized[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
