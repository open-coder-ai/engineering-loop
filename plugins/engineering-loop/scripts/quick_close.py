"""The quick path's verify stage: verify, sealed, evidence (reached through quick_step.py).

The record's own scripts do the work (verify_checkout, verify_record, save-evidence); these commands run them in order,
build the agents' prompts and stop on anything that is not a pass.
"""
import contextlib
import json
import os
import re

import quick_check
import quick_context as context
import quick_prompt
from gate_base import git
from loop_md import read_text, stop

FULL_PATH_ADVICE = re.compile(r"\s*Fix it through the plan stage[^\n]*")
ANSWER = re.compile(r"evidence\s*\[?(\d+)\]?:\s*(fix|keep:\s*\S.*)")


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


def verify(args):
    """A clean, up-to-date branch in a fresh checkout, stamped, and the verifier asked for."""
    ctx = context.load(args.repo)
    if git(ctx.repo, "status", "--porcelain", "--untracked-files=all").strip():
        stop("the work tree is not clean: commit the task (review prints the commands) or move what is not the task's")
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
        stop(f"the diff does not pass its checks; run: {context.stage_command('check-task', '--tests', '[line]')}")
    expected = os.path.join(ctx.spec, ".run", "prompts", "expected")
    roles = read_text(expected).split() if os.path.exists(expected) else []
    if not roles or not all(os.path.exists(quick_prompt.target_path(ctx, role)) for role in roles):
        stop(f"the task's review is not saved; run: {context.stage_command('review')}")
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
    quick_prompt.agent(ctx, "verify", stamp.strip())
    print(f"then: {context.stage_command('sealed')}")
    return 0


def verify_fail(ctx, why):
    """A failed verify: one builder fix round inside the brief, then a fresh verifier; after that, the person."""
    print(why)
    if context.events(ctx, "fix-round", stage="verify"):
        print("Second failed verify: stop and report to the person. There is never a third.")
        return 1
    context.record(ctx, "fix-round", "--stage", "verify")
    print(f"Send the same builder agent (SendMessage): Read {context.shown_path(ctx.spec, 'verify.md')}; fix only the "
          "failing rows, inside the plan's files; a test first where none proves the row.\n"
          "A row the brief does not cover (a plan gap): stop and ask the person; never widen it.\n"
          f"then: {context.stage_command('check-task', '--tests', '[line]')}, review, commit, verify")
    return 1


def sealed(args):
    """After the verifier: the checkout is unchanged, the table is sealed and checked; then your own suite run."""
    ctx = context.load(args.repo)
    ctx.checkout = checkout_of(ctx)
    code, out = context.run("verify_checkout.py", "status", ctx.checkout, repo=ctx.repo)
    print(out.strip())
    if code:
        stop("setup or tests changed candidate files: discard this result, keep the checkout, run verify again")
    for words in (("seal", ctx.spec), ("check", ctx.spec, "--pr")):
        code, out = context.run("verify_record.py", *words, repo=ctx.repo)
        print(FULL_PATH_ADVICE.sub("", out).strip())
        if code and words[0] == "check" and re.search(r"(?im)\|\s*fail\s*\|", read_text(
                os.path.join(ctx.spec, "verify.md"))):
            return verify_fail(ctx, "verify: a requirement failed")
        if code:
            stop("give this refusal to the same verifier agent (SendMessage), then run sealed again; record a wrong "
                 "report: collect_run_summary.py end ... --amend --wrong-report")
    print(f"Re-run the full suite once yourself in {context.shown_path(ctx.checkout)} and open the tests and code "
          "lines verify.md cites. A red test not failing the same way in baseline.md is a regression: tell the person "
          "it is a fail.")
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(ctx.spec, ".run", "handoff", "branch", "yagni-evidence.md"))
    quick_prompt.agent(ctx, "evidence", context.head(ctx.repo))
    print(f"then: {context.stage_command('evidence')}")
    return 0


def answered(listing, answers):
    """Return (items with no answer, items answered fix) of the evidence listing."""
    items = re.findall(r"(?m)^(\d+)\. ", listing)
    said = dict(ANSWER.findall(answers))
    return [item for item in items if item not in said], [item for item in items if said.get(item) == "fix"]


def evidence(args):
    """Save the evidence listing, then its answers; on a clean result commit verify.md and clear the checkout."""
    ctx = context.load(args.repo)
    ctx.checkout = checkout_of(ctx)
    branch = os.path.join(ctx.spec, ".run", "handoff", "branch")
    listing = os.path.join(branch, "yagni-evidence.md")
    reply = quick_prompt.reply_path(ctx, "evidence")
    if os.path.exists(reply):
        code, out = context.run("collect_run_summary.py", "save-evidence", ctx.spec, "--file", reply, repo=ctx.repo)
        print(out.strip())
        if code:
            stop("the listing was refused; send the same agent that line and write its new reply to the same file")
        os.remove(reply)
        if re.search(r"(?m)^1\. ", read_text(listing)):
            quick_prompt.agent(ctx, "answers")
            print(f"then: {context.stage_command('evidence')}")
            return 0
    elif not os.path.exists(listing):
        stop(f"no listing is saved; write the reviewer's whole reply to {context.shown_path(reply)}, unchanged "
             "(none or unreadable: write an empty file and say so in the summary)")
    if re.search(r"(?m)^1\. ", read_text(listing)):
        answers = quick_check.save_reply(ctx, "answers")
        missing, fix = answered(read_text(listing), read_text(answers))
        if missing:
            stop(f"items {', '.join(missing)} have no answer: send the same reviewer agent that, then evidence again")
        if fix:
            return verify_fail(ctx, f"scope finding: evidence item(s) {', '.join(fix)} answered fix ({answers})")
    return passed(ctx)


def passed(ctx):
    """Scan, commit verify.md, clear the checkout and point to ship."""
    for script, *words in quick_check.guard_scan(ctx, ctx.checkout):
        code, out = context.run(script, *words, repo=ctx.repo)
        print(out.strip())
        if code:
            stop("the guard scan blocks or did not run: a blocking row is a verify fail; never read an error as clean")
    if git(ctx.repo, "ls-files", ".chock").strip():
        print("Chock is at the repo level: run `chock check`, add its result to verify.md; a failure is a fail.")
    quick_check.take_snapshot(ctx)  # verified as it is: a later change needs a review or a CI round again
    context.commit_specs(ctx, "verify", "verify.md")
    code, out = context.run("verify_checkout.py", "clean", ctx.checkout, repo=ctx.repo)
    print(out.strip())
    print(f"verified. then: {context.stage_command('ship')}")
    return 0
