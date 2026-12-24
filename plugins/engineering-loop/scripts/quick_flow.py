"""The quick path's stage commands up to the build: brief, build, red, lock (reached through quick_step.py).

Each works out paths and flags from the record, does the loop's own bookkeeping and prints what the lead does next.
None commits or pushes in the production repo and none takes a person's step: the lead runs those commands, where the
gate reads them.
"""
import json
import os
import shlex
import re

import agent_seal_review
import check_coverage_quick as critic
import quick_build
import quick_correct
import quick_context as context
import quick_late
import quick_prompt
import quick_runs
import run_log_reply
import quick_record
from gate_base import git
from loop_md import read_text, section, stop, write_atomic


def critic_reply(ctx, sealed=None):
    """Save the critic's sealed report (in a run with no seals, the reply file) as critic-review.json and bind it to
    spec.md and plan.md; a report that is not its JSON is never saved."""
    path = quick_prompt.reply_path(ctx, "critic")
    text = sealed or read_text(path).strip()
    found = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        review = json.loads(found.group(0) if found else "")
        critic.parse(review)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        if sealed:
            agent_seal_review.refused(ctx.spec, sealed)
            stop("REFUSED: the critic's report is not its JSON review; nothing was saved. Send the same critic agent "
                 "this line (SendMessage) and run brief again; if it gives no other report, brief asks a new critic")
        stop(f"REFUSED: the critic's reply ({context.shown_path(path)}) is not its JSON review; nothing was saved. "
             "Send the same critic agent this line (SendMessage) and run brief again; only if it is refused "
             "unchanged, write its new reply to that file first")
    write_atomic(critic.review_path(ctx.spec), json.dumps(review) + "\n")
    if os.path.exists(path):
        os.remove(path)
    code, out = context.run("check_coverage.py", ctx.spec, "--seal-critic", repo=ctx.repo)
    if code:
        stop(out.strip())


def current_review(ctx):
    """Say whether critic-review.json is sealed to the spec and plan as they are now."""
    path = critic.review_path(ctx.spec)
    if not os.path.exists(path):
        return False
    try:
        held = json.loads(read_text(path))
        return all(held.get(key) == value for key, value in critic.hashes(ctx.spec).items())
    except (ValueError, AttributeError):
        return False


def brief(args):
    """Writer, enforced size, critic (sealed), one fix round, then what the person approves."""
    ctx = context.load(args.repo)
    request = os.path.join(ctx.spec, ".run", "request.md")
    if not all(os.path.exists(os.path.join(ctx.spec, name)) for name in ("spec.md", "plan.md")):
        if not os.path.exists(request):
            stop(f"write the request to {context.shown_path(request)} first")
        quick_prompt.agent(ctx, "writer")
        print(f"If it replies `not quick: [reason]`, tell the person as below. Else: {context.stage_command('brief')}")
        return 0
    code, out = context.run("check_size.py", ctx.spec, "--stage", "plan", "--quick", repo=ctx.repo)
    if code:
        print(out.strip())
        full = context.command("quick_record.py", "full", context.path_word(ctx.spec), "--by", "[name]")
        print("NOT SMALL. Tell the person these reasons in plain words, offer the full path and wait (--no-questions: "
              "take it, marked assumed). Never switch silently or trim the request. To take it, run on its own (their "
              "Allow): " + full
              + "\nthen load the engineering-loop:run skill and take its steps 2 to 6. Otherwise stop.")
        return 1
    sealed = agent_seal_review.critic(ctx)
    if sealed:
        critic_reply(ctx, sealed)
    elif sealed == "" or not current_review(ctx):
        reply = quick_prompt.reply_path(ctx, "critic")
        if sealed is None and os.path.exists(reply):
            run_log_reply.refresh(ctx.spec, reply)
        if sealed == "" or not os.path.exists(reply):
            if quick_late.running(ctx.spec, os.path.basename(reply)):
                print("The critic is still in the background: wait for its completion notice, then: "
                      + context.stage_command("brief"))
                return 0
            agent_seal_review.agent(ctx, "critic")
            print(f"then: {context.stage_command('brief')}")
            return 0
        critic_reply(ctx)
    code, out = context.run("check_coverage.py", ctx.spec, "--quick", repo=ctx.repo)
    if code or critic.critic_said(ctx.spec) and not context.events(ctx, "fix-round", stage="spec"):
        return brief_findings(ctx, out)
    context.commit_specs(ctx, "plan", "spec.md", "plan.md")
    context.progress(ctx, "plan")
    show(ctx)
    return 0


def brief_findings(ctx, out):
    """Send the findings back to the writer once; what is left of the critic's goes to the person with the brief."""
    print(out.strip())
    if context.events(ctx, "fix-round", stage="spec"):
        print("The one fix round is used. Show the person these findings and ask: they change the brief, take the "
              "full path, or stop.")
        return 1
    context.record(ctx, "fix-round", "--stage", "spec")
    path = os.path.join(ctx.spec, ".run", "prompts", "writer-fix.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, f"The checks found this in your spec.md and plan.md. Fix only these, inside the request:\n{out}")
    print(f"Send the same writer agent (SendMessage): Read {context.shown_path(path)} and do it.\n"
          f"then: {context.stage_command('brief')}")
    return 1


def git_name(repo):
    """Return git's user name when a command line can carry it as one written-out word, else ''."""
    done = context.process(["git", "-C", repo, "config", "--get", "user.name"], repo)
    name = done.stdout.strip() if done.returncode == 0 else ""
    return name if name.isprintable() and not name.startswith("-") and not set("$`\\") & set(name) else ""


def show(ctx):
    """Print what the person approves, and the one command that records it."""
    spec_text = read_text(os.path.join(ctx.spec, "spec.md"))
    plan_text = read_text(ctx.plan)
    print("THE BRIEF. Show the person all of it, in plain words:")
    texts = [(spec_text, title) for title in ("Goal", "Requirements", "Not doing", "Assumed")]
    for text, title in [*texts, (plan_text, "Decisions")]:
        held = [line for line in section(text, title) if line.strip()]
        if held:
            print(f"## {title}", *held, sep="\n")
    print("## Files declared", *sorted(quick_build.declared_files(plan_text)), sep="\n")
    said = critic.critic_said(ctx.spec)
    if said:
        print("## The critic's findings (show every one; they do not stop an approval)", *(f"- {x}" for x in said),
              sep="\n")
    name = git_name(ctx.repo)
    print("Then run on its own, as one command (the permission prompt is their approval, and shows the name, git's "
          "user name):" if name else "Git has no user name here: in one question, ask them to approve and for the name "
          "to record. Then run on its own, as one command with that name (the permission prompt is their approval):")
    print(context.command("check_backlog.py", "approve", context.path_word(ctx.spec), "--by",
                          shlex.quote(name) if name else "[name]"))
    print(f"Nothing is built before it. An edit of spec.md or plan.md voids it: run brief again.\n"
          f"after their Allow: {context.stage_command('build')}")


def build(args):
    """The approved brief to the builder's tests: baseline, prompt."""
    ctx = context.load(args.repo)
    refused = quick_record.approval_findings(ctx.spec)
    if refused:
        stop("REFUSED: " + "; ".join(refused))
    write_atomic(os.path.join(ctx.spec, ".run", "task-T01.md"),
                 f"T01 is the only task: its entry, approach and coverage are in {context.shown_path(ctx.plan)}\n")
    context.progress(ctx, "build")
    baseline = os.path.join(ctx.spec, ".run", "handoff", "baseline.md")
    if not os.path.exists(baseline):
        os.makedirs(os.path.dirname(baseline), exist_ok=True)
        results = quick_runs.run(ctx, ctx.repo, quick_runs.TESTS + quick_runs.LINT)
        if not results or any(code is None for _, code, _ in results):
            print("Baseline by hand: run the settings file's test and lint commands; with the Write tool put each "
                  f"failing test's line, or `none`, in {context.shown_path(baseline)}.\n"
                  f"then: {context.stage_command('build')}")
            return 0
        write_atomic(baseline, quick_runs.baseline_text(results))
    quick_prompt.agent(ctx, "tests")
    print("Then this finds the new tests, runs them and records each failure:\n"
          + context.stage_command("red") + "   (or --test [file::name] for each, to name them yourself)\n"
          "Read each recorded line: the test must fail because the behaviour is missing. A new package: the builder "
          f"writes stubs; commit them alone, `stub: {ctx.feature} T01 stubs`, and add --stub [file]. An `Unchanged:` "
          "pin test has no red run.")
    return 0


def red(args):
    """Run the tests and record a red run for each named test; with --output, record that one line as given."""
    ctx = context.load(args.repo)
    stubs = [word for stub in args.stub or () for word in ("--stub", stub)]
    tests = args.test or quick_runs.new_tests(ctx)
    if not args.test:
        if not tests:
            stop("no new test was found in the changed test files: name each with --test [file::name]")
        print("New tests in the diff: " + ", ".join(tests))
    results, lines = [], {(tests or [""])[0]: args.output}
    if args.output and len(args.test or ()) != 1:
        stop("--output goes with one --test")
    if not args.output:
        results = quick_runs.run(ctx, ctx.repo, quick_runs.TESTS)
        found = {name: line for _, code, out in results if code for name, line in quick_runs.failures(out).items()}
        lines = {test: quick_runs.line_for(test, found) for test in tests}
    for test, line in lines.items():
        if line:
            context.record(ctx, "red", "--task", "T01", "--test", test, "--output", line, *stubs, "--repo", ctx.repo)
            print(f"red run recorded for {test}: {line}")
    missing = [test for test, line in lines.items() if not line]
    if missing:
        print(*(quick_runs.end(out) for _, code, out in results if code), sep="\n")
        print(f"NOT RECORDED: {', '.join(missing)}. A test that does not fail proves nothing: send it back. Where "
              "it does fail and only its line was not found, record it with its failing line:\n"
              + context.stage_command("red", "--test", "[file::name]", "--output", "'[its failing line]'"))
        return 1
    if quick_correct.say(ctx) is None:
        lock_line(ctx)
    return 0


def lock_line(ctx):
    """Print the one line that commits the tests and locks them."""
    print("Commit the tests alone (no production code) and lock them, as one command:")
    print(context.NO_ATTRIBUTION)
    print(context.commit_line(ctx, context.words(context.pending(ctx)) or "[the test files]",
                              f"test: {ctx.feature} T01 tests: {context.title(ctx)}", "lock"))
    print("A fixture or runner config the lock must hold: add --also [file] (--pin [file]) to the end of the line.")


def lock(args):
    """Once the tests are committed, lock them and hand the builder part 2."""
    ctx = context.load(args.repo)
    subject = git(ctx.repo, "log", "-1", "--format=%s", f"{ctx.base}..HEAD").strip()
    if context.pending(ctx) or "T01 tests:" not in subject:
        lock_line(ctx)
        return 0
    words = [word for name in args.also or () for word in ("--also", name)]
    words += [word for name in args.pin or () for word in ("--pin", name)]
    code, out = context.run("check_tests_locked.py", "lock", ctx.spec, "--task", "T01", "--commit",
                            context.head(ctx.repo), *words, repo=ctx.repo)
    print(out.strip())
    if code:
        return code
    context.commit_specs(ctx, "T01 tests locked", "tests-lock.json")
    path = os.path.join(ctx.spec, ".run", "prompts", "code.md")
    write_atomic(path, "\n".join([
        f"Your tests are committed and locked at {context.head(ctx.repo)}. Part 2: the code. Never touch the tests; "
        "say TEST DISPUTE if one is wrong, PLAN GAP (one question) if the plan is silent or wrong.",
        quick_prompt.HOW,
        quick_prompt.look(ctx),
        quick_prompt.plan_packs(ctx, ["Code"])]) + "\n")
    print(f"Send the same builder agent (SendMessage): Read {context.shown_path(path)} and do it.")
    print(f"then (it runs the tests, lint and every check): {context.stage_command('check-task')}")
    return 0
