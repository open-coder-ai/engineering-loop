"""A locked test that changed on a quick run: the lines `red` and `check-task` print so the change can be approved.

The lead types the lock itself (check_tests_locked.py, which no offered allow rule covers); nothing here records,
approves or commits anything.
"""
import os

import check_tests_locked
import loop_paths
import quick_context as context
from check_sizing import is_test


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


def say(ctx):
    """Print who approves the changed locked test and the lines that record it; return False when none changed."""
    names, gone = changed(ctx)
    if not names:
        return False
    print("LOCKED TEST CHANGED: " + ", ".join(names))
    if gone:
        print("A locked test was removed or replaced: stop and ask the person. Nothing here records that.")
        return True
    fresh = [name for name in context.pending(ctx) if is_test(name) and name not in names]
    files = context.words(sorted(names + fresh))
    manifest = context.path_word(ctx.spec, ".run", "handoff", "T01", "correction.json")
    print("Someone who did not write the change approves it first. Send the reviewer agent (the same one where there "
          f"is one, SendMessage) this line: Run `git diff HEAD -- {files}` and read new files. Reply APPROVE or "
          "REFUSE and why: is each change right, with no check weakened?")
    print("On REFUSE stop and ask the person. On APPROVE, first record the red run of a new test (red --test), then "
          "run these, in order, [why] in a few plain words:")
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
    return True
