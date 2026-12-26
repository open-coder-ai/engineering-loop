"""Check 6 of preflight: each command in preflight.md passes in a fresh clone of HEAD."""
import re
import tempfile

import loop_paths
import preflight_commands_new as new
import project_run
import suite_box
import suite_clone
import toolchain
from onboard_remote import is_path
from preflight_base import no_gh, no_origin, plain, raw, run, unnamed
from preflight_commands_why import cause, tail
from preflight_repo import remote_heads
from preflight_runner import NO_USER_SITE, probe_runner
from preflight_toolchain import prepare

COMMANDS = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
            "Rule tests")
LATER = project_run.LATER


def check_commands(ctx):
    """Check 6: each command in preflight.md passes in a fresh clone of HEAD, run as the driver runs it."""
    commands, later = [], []
    for label in COMMANDS:
        value = raw(ctx["pre"], label) or ""
        found = [item.strip() for item in re.findall(r"`([^`]+)`", value)]
        if LATER in value.lower():
            later += found or [label]
        elif not unnamed(value) or found:
            commands += [item for item in found if item.lower() != "none"]
    waiting = f"; {len(later)} wait for the skeleton item" if later else ""
    unrunnable = []
    for command in commands + [item for item in later if item not in COMMANDS]:
        try:
            suite_clone.command_argv(command)
        except suite_clone.NoShell as error:
            unrunnable.append(str(error))
    if unrunnable:
        return "fail", "; ".join(unrunnable) + ("; a person must install bash (on Windows, Git for Windows) or "
                                                "correct preflight.md")
    every = commands + [item for item in later if item not in COMMANDS]
    provided, text = prepare(ctx, every)  # the venv comes first: the runner is probed inside it
    if provided == "fail":
        return "fail", text
    waiting += f"; {text}" if text else ""
    runner, line = probe_runner(ctx, every)
    if runner == "fail":
        return "fail", line
    waiting += "" if runner == "skipped" else f"; {line}"
    if ctx.get("repo_only") and later:
        return "fail", (f"{', '.join(later)} wait for a skeleton item; before the backlog is written, the default "
                        "branch needs a test command that passes: draft the bootstrap (a CI workflow, the test "
                        "folders, one passing test) for a person to commit and push, and name its commands")
    if not commands:
        return "skipped", "preflight.md names no command to run" + waiting
    code, head = suite_clone.git(ctx["root"], "rev-parse", "--verify", "HEAD")
    if code != 0:
        return "fail", f"the production clone has no commit to run the commands on ({head}); a person must check it"
    ctx.pop("after", None)
    if ctx.get("repo_only") and no_gh(ctx) and loop_paths.git(ctx["root"], "remote", "get-url", "origin") is None:
        ctx["after"] = ("skipped", "origin compare: not run: " + no_origin(ctx["root"]) +
                        ", so HEAD was not compared with origin's default branch")
    elif ctx.get("repo_only"):
        default = plain(raw(ctx["pre"], "Default branch")) or "main"
        _, branches, why = remote_heads(ctx["root"], default)
        origin = loop_paths.git(ctx["root"], "remote", "get-url", "origin") or ""
        if why and is_path(origin):  # as in check mode, which never reads origin: a path the loop's git cannot read
            ctx["after"] = ("skipped", f"origin compare: not run: origin {origin} is a local path git cannot read "
                            f"({why}), so HEAD was not compared with origin's default branch; a project run needs "
                            "an https or ssh origin")
        elif branches.get(default) != head.strip():
            return "fail", (f"the commands run on the clone's HEAD {head.strip()[:12]}, which is not origin's {default}"
                            f" ({why or (branches.get(default) or 'no such branch')[:12]}); a person must push "
                            f"{default} (the bootstrap included) and check it out, then run this again")
    failed, shown, unrun = [], [], []
    settings = suite_clone.settings_of(ctx["root"])
    ctx["keep"] = suite_clone.kept(settings)
    with tempfile.TemporaryDirectory() as where:
        try:
            tree = suite_clone.checkout(ctx["root"], where, head)
            suite_clone.cut(tree)
        except suite_clone.Failed as error:
            return "fail", f"{error}; a person must check the production clone"
        # the driver runs the suite with its own PYTHON* variables: the same three in a hand run, so a pass means both
        env = {**toolchain.with_venv(suite_clone.environment(tree=tree, keep=ctx["keep"]),
                                      ctx["root"]), **NO_USER_SITE}
        env.pop("PYTHONPYCACHEPREFIX", None)  # a driver-private folder, which a hand run cannot have
        for command in commands:
            wait = new.waits(ctx, command, tree)
            code, why = (0, "") if wait else suite_box.boxed_run(ctx, command, env, tree, run, ctx["timeout"])
            if wait:
                unrun.append(f"`{command}`: {wait}")
            elif code is None:
                failed.append(f"`{command}` could not run ({why})")
            elif code != 0:
                reason = cause(command, why, env, tree, code)
                failed.append(f"`{command}` exited {code}" + (f": {reason}" if reason else ""))
                shown += [] if shown else [f"    output of `{command}`:"] + [f"    | {line}" for line in tail(why)]
    if failed:
        names = suite_clone.dropped(keep=ctx["keep"])
        said = " ".join(suite_clone.said(settings or "engineering-loop.md", ctx["keep"]))
        without = f" and without {', '.join(names)}" if names else ""
        return "fail", ("; ".join(failed) + f"; the commands ran as the driver runs them, in a fresh clone of "
                        f"{head[:12]} cut off from its origin{without}; a person must make each command pass there "
                        "(a test that needs a git or GitHub credential cannot be an approved command), or correct "
                        "preflight.md"
                        + (f". {said}" if said else "")
                        + "".join("\n" + line for line in shown))
    later_on = "; not run, a feature makes what they test: " + "; ".join(unrun) if unrun else ""
    if len(unrun) == len(commands):
        return "skipped", f"no command ran{later_on}" + waiting
    return "pass", (f"{len(commands) - len(unrun)} command(s) ran and passed in a fresh clone of {head[:12]}"
                    f"{later_on}" + new.settle(waiting, ctx["root"]))
