"""The quick path's build checks and task review: check, review (reached through quick_step.py).

`check` runs every script check of the task's diff in one call and, when they hold, asks for the reviewers. `review`
saves their replies (run-log hook's copy), lists what blocks and, when nothing does, prints the commit commands.
"""
import gate_has_project
import json
import os
import tempfile

import quick_context as context
import quick_correct
import quick_prompt
import quick_runs
import run_log_reply
import quick_record
from check_sizing import changed_files, is_test
from collect_run_summary_findings import blocking_lines
from gate_base import git
from loop_md import clean_text, is_build_output, read_text, stop, tracked_at, write_atomic

on_guard = gate_has_project.Part("project_guard")

ROUNDS = 3


def diff_files(ctx):
    """Return the run's changed files, build output left out."""
    held = tracked_at(ctx.repo)
    return sorted(name for name in changed_files(ctx.repo, ctx.base, None) if not is_build_output(name, tracked=held))


def guard_scan(ctx, repo):
    """Return the guard scan call the preflight's Packs segment asks for, as build step 5a does; none without one."""
    path = os.path.join(ctx.spec, "preflight.md")
    if not os.path.exists(path) or "Guard scan: off" in read_text(path):
        return []
    chosen = on_guard.read_packs(read_text(path))
    if chosen is None:
        with open(on_guard.INDEX, encoding="utf-8") as handle:
            chosen = [pack["id"] for pack in json.load(handle)["packs"]]
    scan = ("guard_scan.py", "scan", "--repo", repo, "--base", ctx.base, "--head", "HEAD", "--packs", ",".join(chosen))
    return [scan] if chosen else []


def checks(ctx):
    """Return (failed, the text of every check): the four task checks, the quick path's own, sizing, new packages."""
    calls = [("check_task.py", ctx.spec, "--task", "T01", "--base", ctx.base, "--repo", ctx.repo),
             ("quick_build.py", "check", ctx.spec, "--repo", ctx.repo, "--base", ctx.base),
             ("check_new_dependencies.py", ctx.plan, "--task", "T01", "--base", ctx.base, "--repo", ctx.repo)]
    failed, said = False, []
    for script, *words in calls:
        code, out = context.run(script, *words, repo=ctx.repo)
        failed = failed or bool(code)
        said.append(out.strip())
    return failed, "\n".join(said)


def blob(ctx, spec):
    """Return the object id of a rev:path, or None when there is none."""
    return (git(ctx.repo, "rev-parse", "--verify", "--quiet", spec, check=False) or "").strip() or None


def content(ctx, name):
    """Return the object id of a work-tree file, written to the object store; None when it is not there."""
    if not os.path.lexists(os.path.join(ctx.repo, name)):
        return None
    return git(ctx.repo, "hash-object", "-w", "--", name).strip()


def merged(ctx, ours, old, new):
    """Return the id of a clean three-way merge of the reviewed file with what the base gained, else None."""
    if not (ours and old and new):
        return None
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for label, oid in (("ours", ours), ("old", old), ("new", new)):
            paths.append(os.path.join(folder, label))
            with open(paths[-1], "wb") as handle:
                handle.write(context.raw(ctx.repo, "cat-file", "blob", oid))
        done = context.process(["git", "merge-file", "-q", *paths], folder)
        return None if done.returncode else git(ctx.repo, "hash-object", "-w", "--", paths[0]).strip()


def snapshot_path(ctx):
    """Return the file that keeps what the reviewers were asked to read."""
    return os.path.join(ctx.spec, ".run", "prompts", "reviewed")


def take_snapshot(ctx):
    """Keep the base and each changed file's content as the reviewers are asked to read them."""
    held = {"base": ctx.base, "ci_rounds": len(context.events(ctx, "fix-round", stage="ship")),
            "files": {name: content(ctx, name) for name in diff_files(ctx)}}
    os.makedirs(os.path.dirname(snapshot_path(ctx)), exist_ok=True)
    write_atomic(snapshot_path(ctx), json.dumps(held) + "\n")


def changed_since_review(ctx):
    """Return the files that are no longer what the reviewers were asked to read. A clean merge of the default
    branch is not a change."""
    held = json.loads(read_text(snapshot_path(ctx)))
    before = held["files"]
    now = diff_files(ctx)
    found = sorted(set(before) ^ set(now))
    for name in sorted(set(before) & set(now)):
        current = content(ctx, name)
        if current != before[name] and (current is None or current != merged(
                ctx, before[name], blob(ctx, f"{held['base']}:{name}"), blob(ctx, f"{ctx.base}:{name}"))):
            found.append(name)
    return found


def require_review_holds(ctx):
    """Stop when the diff is not the one the reviewers were asked to read."""
    changed = changed_since_review(ctx) if os.path.exists(snapshot_path(ctx)) else ["(no review was asked)"]
    if changed:
        stop(f"changed since the review was asked: check-task again ({', '.join(map(clean_text, changed))}): "
             + context.stage_command("check-task"))


def fix_message(ctx, name, text):
    """Write a fix round's inputs and print whom to send it to; return 1. After ROUNDS rounds, stop and ask."""
    done = len(context.events(ctx, "fix-round", stage="build", task="T01"))
    if done >= ROUNDS:
        print(f"{ROUNDS} fix rounds are used. Stop and ask the person in plain words (what failed, what was tried).")
        return 1
    context.record(ctx, "fix-round", "--stage", "build", "--task", "T01")
    path = os.path.join(ctx.spec, ".run", "prompts", f"{name}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, "Fix only this. Run the failing check first; write Cause:, Evidence: and Not the cause: lines "
                       "in impl-notes.md. Never touch a locked test; add nothing the plan does not have.\n"
                       f"A blocking [behaviour] finding gets its new test first (tests only, then stop).\n{text}\n")
    if done == ROUNDS - 1:
        quick_prompt.agent(ctx, "tests", context.shown_path(path))
        print("This is the last round: a new builder, not the earlier one.")
    else:
        print(f"Send the same builder agent (SendMessage): Read {context.shown_path(path)} and do it.")
    return 1


def check(args):
    """Run the tests, lint and every check of the task's diff; on a pass, ask for the reviewers."""
    ctx = context.load(args.repo)
    results = quick_runs.run(ctx, ctx.repo, quick_runs.TESTS + quick_runs.LINT)
    ran, red = quick_runs.judge_runs(results, os.path.join(ctx.spec, ".run", "handoff", "baseline.md"))
    if not ran and not args.tests:
        stop("not every command could run here: run it yourself, then add --tests '[its real result line]'")
    note = [f"{command}: {quick_runs.end(out, 3, 120, ' · ')}" for command, code, out in results if code is not None]
    note = " · ".join(note + [] if ran else note + [args.tests])
    failed, said = checks(ctx)
    failed, said = failed or bool(red), "\n".join([said, *red])
    print(said)
    new = context.new_since_open(ctx)
    if new:
        print(f"New since the run began, not in the plan: {', '.join(map(clean_text, new))}. If the task needs it, "
              "stop and ask the person; else leave it out.")
    if failed:
        if asked := quick_correct.say(ctx):
            return 1
        code, out = context.run("collect_run_summary.py", "fingerprint", ctx.spec, "--task", "T01", repo=ctx.repo,
                                stdin=said)
        if code == 1:
            print("Same failure as the last round: stop and ask the person.")
            return 1
        if "UNDECLARED" in said or "does not declare" in said:  # the plan is the limit
            print("More than the brief: stop and ask the person. They change the brief (then critic, seal, approve "
                  "again), take the full path, or stop. Never widen it yourself.")
            return 1
        return fix_message(ctx, "fix-checks", said) if asked is None else quick_correct.spend(ctx, ROUNDS)
    unread = [line for line in said.splitlines() if line.startswith("new dependencies: NOT CHECKED")]
    quick_prompt.agent(ctx, "review", "\n".join([note, *unread]))
    expected = ["review"]
    if "security reviewer agent: yes" in said:
        quick_prompt.agent(ctx, "security")
        print("Start both in one message; give neither the other's findings.")
        expected.append("security")
    write_atomic(os.path.join(ctx.spec, ".run", "prompts", "expected"), " ".join(expected) + "\n")
    take_snapshot(ctx)
    print(f"then: {context.stage_command('review')}")
    return 0


def save_reply(ctx, role):
    """Save a reviewer's reply as its findings file; return the file. A refused or missing reply stops here, and
    nothing is saved: the reply file stays to be read and the same agent answers again."""
    path = quick_prompt.target_path(ctx, role)
    reply = quick_prompt.reply_path(ctx, role)
    if os.path.exists(reply) or not os.path.exists(path):
        run_log_reply.refresh(ctx.spec, reply)
    if os.path.exists(path) and not os.path.exists(reply):
        return path
    if not os.path.exists(reply):
        stop(f"no reply of the {role} agent is saved ({context.shown_path(reply)}). Still running: wait for its "
             "notice and run this again. Ended: ask the same agent for its whole reply again (SendMessage), write it "
             "there unchanged, and run this command again")
    code, out = context.run("collect_run_summary.py", "save-findings", ctx.spec, path, "--file", reply,
                            repo=ctx.repo)
    print(out.strip())
    if code:
        stop(f"REFUSED: nothing saved. The reply is {context.shown_path(reply)}; send the same {role} agent the "
             "refusal above (SendMessage) and run this command again; only if it is refused unchanged, write "
             "the corrected reply to that file first")
    os.remove(reply)
    return path


def commit_commands(ctx):
    """Print the one line that commits the code and starts verify."""
    print(context.NO_ATTRIBUTION)
    print("Commit and start verify, as one command:")
    print(context.commit_line(ctx, context.words(name for name in context.pending(ctx) if not is_test(name)),
                              context.subject(ctx, "T01 "), "verify"))


def review(args):
    """Save the reviewers' replies; route what blocks, or print the commit commands."""
    ctx = context.load(args.repo)
    require_review_holds(ctx)
    if args.reproduced is not None:
        counts = ("--security-routed", str(args.security_routed or 0), "--sent-back", str(args.sent_back or 0))
        context.record(ctx, "finding-check", "--task", "T01", "--reproduced", str(args.reproduced), *counts)
        return 0
    roles = read_text(os.path.join(ctx.spec, ".run", "prompts", "expected")).split()
    files = [save_reply(ctx, role) for role in roles]
    blocking = [(path, row) for path in files for row in blocking_lines(read_text(path))]
    if args.fix:
        if not blocking:
            stop("nothing blocks")
        return fix_message(ctx, "fix-review", "Findings files:\n" + "\n".join(
            sorted({context.shown_path(path) for path, _ in blocking})))
    if blocking:
        for path, row in blocking:
            print(f"{os.path.basename(path)}: {clean_text(row)}")
        seen = os.path.join(ctx.spec, ".run", "prompts", "blocking")
        earlier = [line.split("\t", 1) for line in read_text(seen).splitlines()] if os.path.exists(seen) else []
        now = [(os.path.basename(path), row) for path, row in blocking]
        if any(row == was and name != file for name, row in now for file, was in earlier):
            print("The same blocking finding came back: stop and ask the person.")
            return 1
        write_atomic(seen, "".join(f"{name}\t{row}\n" for name, row in now))
        print("Test each: run what it cites, or read the cited line. A security finding is routed either way and never "
              "sent back. Record the batch, then route:")
        print(context.stage_command("review", "--reproduced", "[n]", "--security-routed", "[n]", "--sent-back", "[n]"))
        print(f"{context.stage_command('review', '--fix')}   then, once fixed: check-task, review again")
        return 1
    areas = quick_record.triggered(ctx.repo, ctx.base, "HEAD")
    print("review: nothing blocking" + (f" (security areas: {', '.join(areas)})" if areas else ""))
    commit_commands(ctx)
    return 0

