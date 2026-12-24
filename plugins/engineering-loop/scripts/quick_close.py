"""The quick path's verify stage: verify, seal and sealed (reached through quick_step.py).

The record's own scripts do the work (verify_checkout, verify_record); these commands run them in order, build the
verifier's prompt and stop on anything that is not a pass. The Agent hook seals the table (quick_seal).
"""
import json
import os
import re

import agent_seal_review
import approved_commands
import quick_check
import quick_context as context
import quick_prompt
import quick_runs
import quick_seal
from gate_base import git
from loop_md import read_text, stop
from verify_record_base import CannotJudge

FULL_PATH_ADVICE = re.compile(r"\s*Fix it through the plan stage[^\n]*")
FAILED_ROW = "is 'fail' in verify.md"  # the record check's words for a requirement the verifier marked fail


def record_task(ctx):
    """Record the committed task once, with the declared and actual file counts."""
    if context.events(ctx, "task", task="T01"):
        return
    from quick_build import listed
    declared = listed(read_text(ctx.plan), "T01")
    commits = git(ctx.repo, "rev-list", "--reverse", f"{ctx.base}..HEAD").split()
    words = [word for sha in commits for word in ("--commit", sha)]
    context.record(ctx, "task", "--task", "T01", "--path", "small", "--declared", str(len(declared)), "--actual",
                   str(len(quick_check.diff_files(ctx))), "--repo", ctx.repo, *words)


def checkout_file(ctx):
    """Return the file that keeps the checkout folder of the current verify cycle."""
    return os.path.join(ctx.spec, ".run", "prompts", "checkout")


def checkout_of(ctx):
    """Return the checkout `verify` prepared."""
    if not os.path.exists(checkout_file(ctx)):
        stop(f"no verify checkout; run: {context.stage_command('verify')}")
    return read_text(checkout_file(ctx)).strip()


def uncommitted(ctx):
    """Return what keeps HEAD from being the task: a changed or staged tracked file, or a declared file left
    untracked. Caches and a person's own untracked files are not the task's: the checkout holds the commit only."""
    from quick_build import listed
    changed = git(ctx.repo, "status", "--porcelain", "--untracked-files=no").strip()
    new = git(ctx.repo, "ls-files", "--others", "--exclude-standard").splitlines()
    return changed or set(new) & set(listed(read_text(ctx.plan), "T01"))


def verify(args):
    """A clean, up-to-date branch in a fresh checkout, stamped, and the verifier asked for."""
    ctx = context.load(args.repo)
    approved_commands.require(ctx)
    if uncommitted(ctx):
        stop("the task is not committed: commit it (review prints the commands)")
    if git(ctx.repo, "remote").strip():
        git(ctx.repo, "fetch", "-q", "origin", ctx.default)
        behind = git(ctx.repo, "rev-list", "--count", f"HEAD..origin/{ctx.default}").strip()
        if behind != "0":
            print(f"The default branch moved by {behind} commit(s). Merge it first (a merge commit, never a rebase):\n"
                  f"git merge origin/{ctx.default}\nA conflict: stop and ask the person once a pull request is open, "
                  "else send the builder the conflicted files. After a conflicted merge, check-task and review again. "
                  f"Then: {context.stage_command('verify')}")
            return 1
    failed, said = quick_check.checks(ctx)
    if failed:
        print(said)
        stop(f"the diff does not pass its checks; run: {context.stage_command('check-task')}")
    expected = os.path.join(ctx.spec, ".run", "prompts", "expected")
    roles = read_text(expected).split() if os.path.exists(expected) else []
    if not roles or not all(os.path.exists(quick_prompt.target_path(ctx, role)) for role in roles):
        stop(f"the task's review is not saved; run: {context.stage_command('review')}")
    if unreviewed := agent_seal_review.problem(ctx.spec):
        stop(f"{unreviewed}; run: {context.stage_command('review')}")
    held = os.path.join(ctx.spec, ".run", "prompts", "reviewed")
    rounds = json.loads(read_text(held))["ci_rounds"] if os.path.exists(held) else 0
    if len(context.events(ctx, "fix-round", stage="ship")) == rounds:  # no CI fix since the review
        quick_check.require_review_holds(ctx)
    record_task(ctx)
    code, out = context.run("verify_checkout.py", "prepare", repo=ctx.repo)
    print(out.strip())
    found = re.search(r"(?m)^checkout: (.+)$", out)
    if code or not found:
        stop("no checkout: every requirement is cannot tell for this reason; tell the person, never pass it")
    ctx.checkout = found.group(1).strip()
    os.makedirs(os.path.dirname(checkout_file(ctx)), exist_ok=True)
    with open(checkout_file(ctx), "w", encoding="utf-8") as handle:
        handle.write(ctx.checkout + "\n")
    code, stamp = context.run("verify_record.py", "stamp", ctx.spec, repo=ctx.repo)
    if code:
        stop(stamp.strip())
    context.progress(ctx, "verify")
    prompt, inputs = quick_prompt.agent(ctx, "verify", stamp.strip())
    quick_seal.cycle(ctx.spec, context.head(ctx.repo), prompt, inputs)
    print(f"then: {context.stage_command('sealed')}")
    return 0


def verify_fail(ctx, why):
    """A failed verify: one builder fix round inside the brief, then a fresh verifier; after that, the person."""
    print(why)
    said = quick_seal.held(ctx.spec).get("said")  # ship, or sealed again, says what sealed said
    if not said and context.events(ctx, "fix-round", stage="verify"):
        said = "Second failed verify: stop and report to the person. There is never a third."
    elif not said:
        context.record(ctx, "fix-round", "--stage", "verify")
        said = (f"Send the same builder agent (SendMessage): Read {context.shown_path(ctx.spec, 'verify.md')}; fix "
                "only the failing rows, inside the plan's files; a test first where none proves the row.\n"
                "A row the brief does not cover (a plan gap): stop and ask the person; never widen it.\n"
                f"then: {context.stage_command('check-task')}, review, commit, verify")
    quick_seal.note(ctx.spec, said=said)
    print(said)
    return 1


def seal(args):
    """Seal by hand what the verifier of the last `verify` wrote: only for a run whose agents no hook sees."""
    ctx = context.load(args.repo)
    try:
        line, why = quick_seal.hand(ctx.spec)
    except CannotJudge as error:
        line, why = None, str(error)
    if why:
        stop(f"REFUSED: {why}")
    print(f"{line}\nthen: {context.stage_command('sealed')}")
    return 0


def sealed(args):
    """After the verifier: the checkout is unchanged and the sealed table holds; commit verify.md."""
    ctx = context.load(args.repo)
    approved_commands.require(ctx)
    ctx.checkout = checkout_of(ctx)
    if not quick_seal.held(ctx.spec).get("clean"):
        code, out = context.run("verify_checkout.py", "status", ctx.checkout, repo=ctx.repo)
        print(out.strip())
        if code:
            stop("setup or tests changed candidate files: discard this result, keep the checkout, run verify again")
        quick_seal.note(ctx.spec, clean=True)
    unsealed = quick_seal.findings(ctx.spec, context.head(ctx.repo))
    if unsealed:
        stop(f"verified: {unsealed[0]}")
    code, out = context.run("verify_record.py", "check", ctx.spec, "--pr", repo=ctx.repo)
    print(FULL_PATH_ADVICE.sub("", out).strip())
    if code and FAILED_ROW in out:
        return verify_fail(ctx, "verify: a requirement failed")
    if code:
        stop(f"a refused table is not repaired: {context.stage_command('verify')} (a fresh verifier), unless the line "
             "above says otherwise; record a wrong report: collect_run_summary.py end ... --amend --wrong-report")
    quick_check.take_snapshot(ctx)  # verified as it is: a later change needs a review or a CI round again
    context.commit_specs(ctx, "verify", "verify.md")
    results = quick_runs.run(ctx, ctx.checkout, quick_runs.TESTS)
    ran, red = quick_runs.judge_runs(results, os.path.join(ctx.spec, ".run", "handoff", "baseline.md"))
    if red:
        found = any(quick_runs.failures(out) for _, code, out in results if code)
        print(*red, "REGRESSION: not failing this way in baseline.md. Tell the person it is a fail." if found else
              "Red, and no failing test found in the output: a tool missing in the checkout is set up there and "
              "`sealed` run again; anything else is a fail.", sep="\n")
        return 1
    if not ran:
        print(f"Run the full suite once yourself in {context.shown_path(ctx.checkout)}: a red test not failing the "
              "same way in baseline.md is a fail.")
    print("What verify.md cites, from the verified commit. Read it: is each test about its requirement?")
    print(quick_runs.cited(ctx.checkout, os.path.join(ctx.spec, "verify.md")))
    print("verify.md as sealed:", read_text(os.path.join(ctx.spec, "verify.md")).strip(), sep="\n")
    push = f"git push -u origin {ctx.branch} && " if git(ctx.repo, "remote").strip() else ""
    print(f"then: {push}{context.stage_command('ship')}")
    return 0
