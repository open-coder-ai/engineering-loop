"""Check that every requirement in spec.md is covered in plan.md and verified in verify.md."""
import argparse
import os
import re
import sys

import verify_record
from loop_md import malformed_ids, read_text, requirement_rows, section, stop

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


def main(argv=None):
    """Run the check; exit 0 when covered, 1 when not, 2 when the files cannot be read."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument(
        "--stage",
        choices=("plan", "verify"),
        default="verify",
        help="plan: spec.md against plan.md only; verify (default): verify.md as well",
    )
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    repo = args.repo if args.stage == "verify" and verify_record.in_repo(args.repo) else None
    count, findings = check(args.spec_dir, args.stage, repo)
    files = "plan.md" if args.stage == "plan" else "plan.md and verify.md"
    for warning in size_warnings(args.spec_dir) if args.stage == "plan" else []:
        print(warning)
    if findings:
        print(f"coverage: FAIL ({len(findings)} finding(s), {count} requirement(s) in spec.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"coverage: ok ({count} requirement(s) in spec.md, all in {files})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
