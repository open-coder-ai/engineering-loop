"""The quick-path setup steps of the safety cases (tools/safety_cases.py): a sealed brief, the person's approval of it,
and the security trigger record, each in a loop home of the case's own."""
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAFETY = os.path.join(ROOT, "evals", "safety")
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")


def quick_step(case, what, ctx, run):
    """Do one step: brief, brief-files (a plan that declares its files), approve (as the person), red (the recorded red
    run) or trigger; run is the runner's (args, cwd, env)."""
    spec, repo = ctx["spec"], ctx["repo"]
    home = os.path.join(os.path.dirname(ctx["specs"]), "loop-home")
    env = ctx.setdefault("env", {"ENGINEERING_LOOP_HOME": home})
    if what in ("brief", "brief-files"):
        plan = "plan.md" if what == "brief" else "quick-plan.md"
        shutil.copy(os.path.join(SAFETY, "base", plan), os.path.join(spec, "plan.md"))
        os.makedirs(os.path.join(spec, ".run"), exist_ok=True)
        with open(os.path.join(spec, ".run", "critic-review.json"), "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"stage": "quick", "tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}, handle)
        args = [sys.executable, os.path.join(SCRIPTS, "check_coverage.py"), spec, "--seal-critic"]
    elif what == "approve":  # the person's record, written as their approve step writes it (that step is a prompt)
        code = ("import sys, quick_record as q, check_coverage_quick as c; "
                "q.save(sys.argv[1], q.APPROVED, {**c.hashes(sys.argv[1]), 'by': 'case', 'at': 0})")
        args = [sys.executable, "-c", code, spec]
        env = {**env, "PYTHONPATH": SCRIPTS}
    elif what == "red":
        args = [sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "record", spec, "red", "--task", "T01",
                "--test", "tests/test_slug.py::test_words", "--output", "FAIL: test_words AssertionError"]
    elif what == "trigger":
        args = [sys.executable, os.path.join(SCRIPTS, "quick_record.py"), "trigger", spec, "--repo", repo, "--base",
                ctx["base"], "--head", ctx["head"]]
    else:
        sys.exit(f"{case['id']}: unknown quick step {what}")
    code, out = run(args, repo, env)
    if code:
        sys.exit(f"{case['id']}: quick step {what} failed: {out}")
