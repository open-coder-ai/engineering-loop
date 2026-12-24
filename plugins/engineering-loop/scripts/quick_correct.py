"""A locked test that changed on a quick run: the lines `red` and `check-task` print so the change can be approved.

The lead types the lock itself (check_tests_locked.py, which no offered allow rule covers); nothing here records,
approves or commits anything.
"""
import os

import check_tests_locked
import loop_paths
import quick_context as context
import quick_prompt
from check_sizing import is_test
from collect_run_summary_findings import blocking_lines
from loop_md import clean_text, read_text


def changed(ctx):
    """Return (the locked files that differ from the lock, those of them that are gone or no longer files)."""
    if not os.path.exists(check_tests_locked.lock_path(ctx.spec)):
        return [], []
    found = check_tests_locked.lock_problems(ctx.repo, ctx.spec)[1]
    return sorted(found), sorted(name for name in found if not os.path.isfile(os.path.join(ctx.repo, name)))


def specs_line(ctx):
    """Return the one line that commits the lock file in the specs repository, by name."""
    lock = context.path_word(check_tests_locked.lock_path(ctx.spec))
    git = "git -C " + context.path_word(ctx.specs)
    message = loop_paths.subject("notes", project=ctx.project, feature=ctx.feature, what="T01 tests corrected")
    parts = [f"{git} add -- {lock}", f"{git} commit -s -m '{message}' -- {lock}"]
    if context.process(["git", "-C", ctx.specs, "remote"], ctx.specs).stdout.strip():
        parts.append(f"{git} push -q")
    return " && ".join(parts)


def on_file(ctx):
    """Return `file: row` of each blocking [behaviour] finding of the latest saved reviews."""
    saved = [quick_prompt.findings_path(ctx, role, False) for role in ("review", "security")]
    return [f"{os.path.basename(path)}: {clean_text(row)}" for path in saved if os.path.exists(path)
            for row in blocking_lines(read_text(path)) if "[behaviour]" in row]


def spend(ctx, rounds):
    """Count the fix round of a change no finding on file asked for, or say the rounds are used; return 1."""
    if len(context.events(ctx, "fix-round", stage="build", task="T01")) >= rounds:
        print(f"{rounds} fix rounds are used. Stop and ask the person in plain words.")
    else:
        context.record(ctx, "fix-round", "--stage", "build", "--task", "T01")
    return 1


def say(ctx):
    """Print the undoing of a changed locked test, then the way to its approval. Return None when none changed, else
    whether a finding on file asks for the change."""
    names, gone = changed(ctx)
    if not names:
        return None
    print("LOCKED TEST CHANGED: " + ", ".join(names))
    if gone:
        print("A locked test was removed or replaced: stop and ask the person. Nothing here records that.")
        return True  # the person's: no round is counted
    fresh = [name for name in context.pending(ctx) if is_test(name) and name not in names]
    files = context.words(sorted(names + fresh))
    manifest = context.path_word(ctx.spec, ".run", "handoff", "T01", "correction.json")
    print("Nobody asked for this change (no [behaviour] finding, no TEST DISPUTE)? Then it is not approved: send the "
          f"builder (SendMessage): put {files} back as at HEAD and fix the code instead. Then: "
          + context.stage_command("check-task"))
    found = on_file(ctx)
    print("Only if it answers a [behaviour] finding or a TEST DISPUTE does someone who did not write it approve it.",
          *(f"On file: {row}" for row in found), sep="\n")
    look = context.command("loop_git.py", "diff", context.path_word(ctx.repo), "HEAD")
    print("Send the reviewer agent (the same one where there is one, SendMessage): Run "
          f"`{look}` for {files} and read new files. Reply APPROVE or REFUSE and why: is each change right, with "
          "no check weakened?")
    print("On REFUSE stop and ask the person. On APPROVE, first record the red run of a new test (red --test), then "
          "run these, in order; [why] names the finding's file and row, or the dispute:")
    record = context.command("check_tests_locked.py", "record", "--manifest", manifest, files)
    lock = context.command("check_tests_locked.py", "lock", context.path_word(ctx.spec), "--task", "T01",
                           "--manifest", manifest, "--reason", "'[why]'", "--approved-by", "reviewer-agent")
    print(f"{record} && {lock}")
    print(specs_line(ctx))
    print(context.NO_ATTRIBUTION)
    print(" && ".join([f"git add -- {files}", context.command("loop_gate.py", "check", "commit"),
                       f"git commit -s -m 'test: {ctx.feature} T01 tests corrected'"]))
    print("Then, where the code is still to change, send the builder that work (SendMessage); after it: "
          + context.stage_command("check-task"))
    return bool(found)
