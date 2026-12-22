"""The quick path's plan check: check_coverage --stage plan with the critic's sealed review, and the sizing enforced.

The critic agent writes .run/critic-review.json: {"stage": "quick", "tasks": [{"id": "T01"}], "findings": [{"where":
"T01", "text": "...", "blocking": true}], "verdict": "ok" | "gaps"}. `--seal-critic` binds it to the sha256 of spec.md
and plan.md; any edit of either makes the review stale, as an edit of plan.md does the plan reviewer's. `--quick` is
--stage plan with that review in place of the plan reviewer's, and with check_size_quick.py's rule on top: one small, low-risk task. A
missing or stale review is refused; its findings are not: the person reads them with the brief and decides.
"""
import argparse
import hashlib
import json
import os
import sys

import check_coverage
import check_size_quick
from check_sizing import task_id
from loop_md import console_replace, read_text, section, stop

NOT_REVIEWED = "the critic has not reviewed this spec and plan (no critic-review.json sealed to their current text)"


def review_path(spec_dir):
    """Return the path of the critic's review."""
    return os.path.join(spec_dir, ".run", "critic-review.json")


def hashes(spec_dir):
    """Return the sha256 of spec.md and of plan.md as a dict, as the seal binds them."""
    return {f"{name}_sha256": hashlib.sha256(read_text(os.path.join(spec_dir, f"{name}.md")).encode()).hexdigest()
            for name in ("spec", "plan")}


def parse(review):
    """Return (the task IDs the review lists, its findings as shown text, blocking ones first); raise on a review of
    any other shape."""
    listed = [task["id"].upper() for task in review["tasks"]]
    items = sorted(review["findings"], key=lambda item: item.get("blocking") is not True)
    said = [check_coverage.shown(("blocking: " if item.get("blocking") is True else "")
                                 + f"{item['where']}: {item['text']}") for item in items]
    if review["verdict"] not in ("ok", "gaps"):
        raise ValueError("verdict is ok or gaps")
    return listed, said


def seal(spec_dir):
    """Bind .run/critic-review.json to the spec.md and plan.md it was written for."""
    path = review_path(spec_dir)
    try:
        review = json.loads(read_text(path))
        parse(review)
        review.update(hashes(spec_dir))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        stop(f"{path} is not a critic review; nothing was sealed")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(review, handle)


def critic_said(spec_dir):
    """Return what the critic found, for the person to read; nothing when there is no readable review."""
    try:
        return parse(json.loads(read_text(review_path(spec_dir))))[1]
    except (OSError, SystemExit, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return []


def critic_findings(spec_dir, plan_text):
    """Return why the review does not count: none, a stale one, one that omits a task or says ok with findings."""
    path = review_path(spec_dir)
    if not os.path.exists(path):
        return [NOT_REVIEWED]
    try:
        review = json.loads(read_text(path))
        listed, said = parse(review)
        if any(review.get(key) != value for key, value in hashes(spec_dir).items()):
            return [NOT_REVIEWED]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        return [f"{path} is not a critic review ({type(error).__name__}: {check_coverage.shown(error)})"]
    missing = [f"the critic's review does not list task {task}" for task in map(task_id, section(plan_text, "Tasks"))
               if task and task not in listed]
    liar = ["the critic's review says ok but lists findings"] if said and review["verdict"] == "ok" else []
    return missing + liar


def main(argv=None):
    """Seal the critic's review, or check the quick path's plan; exit 0 when it holds, 1 when not, 2 when unreadable."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder in the specs repo")
    parser.add_argument("--quick", action="store_true", help="check the plan at the plan stage, on the quick path")
    parser.add_argument("--seal-critic", action="store_true",
                        help="bind .run/critic-review.json to spec.md and plan.md")
    args = parser.parse_args(argv)
    if args.seal_critic:
        seal(args.spec_dir)
        return 0
    spec_text = read_text(os.path.join(args.spec_dir, "spec.md"))
    plan_text = read_text(os.path.join(args.spec_dir, "plan.md"))
    count, findings = check_coverage.check(args.spec_dir, "plan")
    sized = check_coverage.size_check(args.spec_dir, plan_text)
    findings += (check_coverage.task_findings(plan_text) + critic_findings(args.spec_dir, plan_text)
                 + (sized[0] if sized else ["spec.md has no Size section (the quick path needs one)"])
                 + check_size_quick.findings(spec_text, plan_text))
    said = critic_said(args.spec_dir)
    if said:
        print(f"critic: {len(said)} finding(s), for the person to read with the brief")
        for finding in said:
            print(f"- {finding}")
    if findings:
        print(f"coverage: fail ({len(findings)} finding(s), {count} requirement(s) in spec.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"coverage: pass ({count} requirement(s) in spec.md, all in plan.md)")
    print("plan tasks: pass (requirement IDs and test-file owners)")
    print(f"size: pass ({sized[1]})")
    print("quick path: pass (one small, low-risk task; the critic's review is sealed to this spec and plan)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
