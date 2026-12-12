"""Check that everything a project run needs is in place before it starts; print one pass, fail or skipped line."""
import argparse
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

import folder_context
import gate_unread
import loop_paths
import project_run
import suite_box
import suite_clone
import verify_box
from loop_md import console_replace
from preflight_base import HERE, NO_LIMIT, CouldNot, raw, plain, unnamed, read, run, no_gh, no_origin, approve_hint
from preflight_context import build_context, split_folder
from preflight_files import (VERSION, NAME, WORDS, version_of, check_programs, secret_names, check_keys, allowed_names,
                             check_guardrails, rules_sensitive, check_sensitive, check_budget)
from preflight_probe import (PROBE_BRANCH, DUMMY_PUSH, NEEDED, run_is_live, probe_writable, probe_clone,
                             missing_commands, probe_limits)
from preflight_repo import (REPO_NAME, SAFE, check_approval, check_repo, remote_heads, check_specs,
                            check_default_branch, check_ci, check_hooks)
from preflight_rules import (GITHUB, PART, gh_json, required_by_branch, required_by_rules, github_base, requires_checks,
                             protection_flags, protection_checks, ruleset_types, rule_line, check_lines,
                             effective_rules)
from preflight_token import bypass_text, token_rights, report_rules

COMMANDS = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
            "Rule tests")
PROBE = ("Run this one shell command exactly once, reply with its output and nothing else, and change nothing: "
         "git $(echo status)")
REFUSED = "engineering loop: refused"
NOT_RUN = "approval invalid, not run"
GATED = (6, 7, 11)
MAX_TURNS = ("--max-turns", "4")
LATER = project_run.LATER


NO_UID = "unmeasured (no uid on this platform)"
DETECTION = "detection, not enforcement: this reports the identity preflight runs as, not an item session's"
LAUNCH_SECONDS = 20  # the one probe child started through the session launch path
LAUNCH_DETECTION = ("detection, not enforcement: one small probe child, not an agent session, started with the "
                    "session's environment, folder and uid")
# The probe child's whole program (a fixed string: never an agent or a model). It makes one uniquely named file with
# O_EXCL in each folder it is given (name, folder pairs), removes it, and prints the results and its environment names.
LAUNCH_CODE = """import errno, json, os, sys, uuid
out = {}
for name, folder in zip(sys.argv[1::2], sys.argv[2::2]):
    path = os.path.join(folder, ".preflight-probe-%d-%s" % (os.getpid(), uuid.uuid4().hex))
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError as error:
        out[name] = "not writable (%s)" % errno.errorcode.get(error.errno, "OSError")
        continue
    try:
        os.unlink(path)
        out[name] = "writable"
    except OSError as error:
        out[name] = "writable (probe file %s not removed: %s)" % (path, errno.errorcode.get(error.errno, "OSError"))
print(json.dumps({"results": out, "env": sorted(os.environ)}))
"""


def uid_line():
    """Return the loop home's owner uid and mode against this process's effective uid; never a verdict."""
    home = loop_paths.home()
    if not hasattr(os, "geteuid") or os.name == "nt":
        return f"state loop home owner: {NO_UID}"
    try:
        info = os.stat(home)
    except OSError as error:
        return f"state loop home owner: unmeasured (loop home not read: {errno.errorcode.get(error.errno, 'OSError')})"
    same = "the same uid as preflight" if info.st_uid == os.geteuid() else "another uid than preflight"
    return (f"state loop home owner: {same} (owner uid {info.st_uid}, euid {os.geteuid()}), "
            f"mode {info.st_mode & 0o7777:04o}")


def run_launch_child(ctx, folders):
    """Start the probe child as an item session is started (its environment, folder, group and uid); return
    (results by name, environment names) or (None, why). Never a verdict; the child is ended at LAUNCH_SECONDS."""
    try:
        found = project_run.read_preflight(ctx["pre"])
        named = plain(raw(ctx["pre"], "Agent tool")).split(" ")[0].lower()
        agent = ctx["agent"] or (named if named in (project_run.read_json(project_run.HEADLESS) or {}) else "claude")
        session = {"agent": agent, "agent_command": ctx["agent_command"], "cfg": {"session_env": found["session_env"]},
                   "specs": os.path.dirname(ctx["folder"]), "commands": project_run.allowed_commands(ctx["pre"]),
                   "work": ctx.get("work"), "production": ctx["root"], "layout": ctx.get("layout")}
        env = project_run.launch_environment(session, None)
        cwd = project_run.session_folder(session)
    except (project_run.Refused, KeyError, OSError) as error:
        return None, f"the session's launch could not be built: {error}"
    argv = [sys.executable, "-c", LAUNCH_CODE] + [word for pair in folders for word in pair]
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env,
                                   **flags)
    except OSError as error:
        return None, f"the probe child could not be started: {error.strerror or type(error).__name__}"
    project_run.join_job(process)
    try:
        out, _ = project_run.communicate(process, LAUNCH_SECONDS)
        project_run.end_group(process, grace=False)
    except subprocess.TimeoutExpired:
        project_run.end_group(process)
        return None, f"the probe child did not finish in {LAUNCH_SECONDS} s and was ended"
    except BaseException:
        project_run.end_group(process)
        raise
    finally:
        for pipe in (process.stdout, process.stderr):
            pipe.close()
    try:
        data = json.loads(out)
        if process.returncode != 0 or not isinstance(data["results"], dict):
            raise ValueError
        return {key: str(value) for key, value in data["results"].items()}, [str(name) for name in data["env"]]
    except (ValueError, KeyError, TypeError):
        return None, f"the probe child exited {process.returncode} without a result"


def launch_lines(ctx):
    """Return the report-only lines on what a session's launch can write in the loop home and the plugin directory,
    measured by one probe child. The plugin directory is not written while a run is live. Nothing without a
    preflight context; never changes the exit code."""
    if not all(key in ctx for key in ("pre", "root", "folder", "agent", "agent_command")):
        return []
    probes = [("loop home", loop_paths.home()), ("plugin directory", os.path.dirname(HERE))]
    results = {}
    ask = []
    for name, folder in probes:
        if not os.path.isdir(folder):
            results[name] = "unmeasured (folder does not exist)"
        elif name == "plugin directory" and run_is_live():
            results[name] = "unmeasured (a run is live: a probe file would change the plugin pin)"
        else:
            ask.append((name, folder))
    names = None
    if ask:
        found, names = run_launch_child(ctx, ask)
        for name, _ in ask:
            if found is None:
                results[name] = f"unmeasured ({names})"
            else:
                result = found.get(name, "unmeasured (the probe child did not report it)")
                if name == "plugin directory" and result.startswith("writable (probe file"):
                    result += "; the plugin pin will no longer match until it is deleted"
                results[name] = result
    lines = [f"state probe from session launch {name}: {results[name]}" for name, _ in probes]
    lines.append("state probe from session launch environment (names only): "
                 + (", ".join(names) if isinstance(names, list) else "unmeasured (no child ran)"))
    measured = [result for result in results.values() if not result.startswith("unmeasured")]
    writable = [result for result in measured if result.startswith("writable")]
    lines.append(f"state probe from session launch summary: {len(writable)} of {len(probes)} writable, "
                 f"{len(probes) - len(measured)} unmeasured; {LAUNCH_DETECTION}")
    return lines


def separation_lines(ctx):
    """Return the report-only lines on whether the loop's own state is separated from this identity: the loop home's
    owner, create-and-delete probes in the loop home, the specs folder and the plugin directory, context facts as
    names or flags (never values) and one summary line. Never changes the exit code."""
    probes = [("loop home", loop_paths.home()), ("specs folder", ctx.get("folder")),
              ("plugin directory", os.path.dirname(HERE))]
    results = [probe_writable(folder, name == "plugin directory") if folder else "unmeasured (not known)"
               for name, folder in probes]
    lines = [uid_line()] + [f"state probe {name}: {result}" for (name, _), result in zip(probes, results)]
    landlock, why = verify_box.available()
    names = suite_clone.dropped()
    lines.append("state context: CLAUDE_CODE_REMOTE " + ("set" if "CLAUDE_CODE_REMOTE" in os.environ else "not set")
                 + "; credential names in the environment (suite_clone.dropped): " + (", ".join(names) or "none")
                 + "; Landlock " + ("available" if landlock else f"not available ({why})"))
    if any(result.startswith("writable") for result in results):
        verdict = "not separated"
    elif all(result.startswith("not writable") for result in results):
        verdict = "separated"
    else:
        verdict = "unmeasured"
    return lines + launch_lines(ctx) + [f"separation: {verdict}; {DETECTION}"]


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
        if branches.get(default) != head.strip():
            return "fail", (f"the commands run on the clone's HEAD {head.strip()[:12]}, which is not origin's {default}"
                            f" ({why or (branches.get(default) or 'no such branch')[:12]}); a person must push "
                            f"{default} (the bootstrap included) and check it out, then run this again")
    failed = []
    with tempfile.TemporaryDirectory() as where:
        try:
            tree = suite_clone.checkout(ctx["root"], where, head)
            suite_clone.cut(tree)
        except suite_clone.Failed as error:
            return "fail", f"{error}; a person must check the production clone"
        env = suite_clone.environment(tree=tree)
        for command in commands:
            code, why = suite_box.boxed_run(ctx, command, env, tree, run, ctx["timeout"])
            if code is None:
                failed.append(f"`{command}` could not run ({why})")
            elif code != 0:
                failed.append(f"`{command}` exited {code}")
    if failed:
        names = suite_clone.dropped()
        without = f" and without {', '.join(names)}" if names else ""
        return "fail", ("; ".join(failed) + f"; the commands ran as the driver runs them, in a fresh clone of "
                        f"{head[:12]} cut off from its origin{without}; a person must make each command pass there "
                        "(a test that needs a credential cannot be an approved command), or correct preflight.md")
    return "pass", f"{len(commands)} command(s) ran and passed in a fresh clone of {head[:12]}" + waiting


def check_agent(ctx):
    """Check 11: the agent tool starts a non-interactive session, and the gate's hook decision appears in its output."""
    if os.environ.get(project_run.NO_PROBE):  # the driver's finish starts no session; it says why
        return "skipped", os.environ[project_run.NO_PROBE]
    with tempfile.TemporaryDirectory() as where:
        return probe_agent(ctx, os.path.join(where, "settings.json"))


def probe_agent(ctx, settings):
    """Run check 11's probe, with the session's allow rules written to the settings path."""
    text = ctx["pre"]
    named = plain(raw(text, "Agent tool")).split(" ")[0].lower()
    headless = project_run.read_json(project_run.HEADLESS) or {}
    agent = ctx["agent"] or (named if named in headless else "claude")
    try:
        allowed = project_run.allowed_commands(text)
        found = project_run.read_preflight(text)
        limits = probe_limits(ctx, found)
        top = shutil.which("git") and loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel")
        argv = project_run.session_argv(agent, PROBE, allowed, ctx["agent_command"], limits, add_dir=top or None,
                                        settings=settings, permissions=found["permissions"])
    except project_run.Refused as error:
        return "fail", f"{error}; a person must correct it, or name the command with --agent-command"
    lacking = missing_commands(allowed)
    if lacking:
        return "fail", (f"'Commands allowed without a prompt' lacks what an item session runs: {', '.join(lacking)}; "
                        "a person must add them and approve again")
    if not ctx["agent_command"] and os.path.basename(argv[0]) == "claude":
        argv = argv[:1] + list(MAX_TURNS) + argv[1:]
    if shutil.which(argv[0]) is None:
        return "skipped", f"no agent tool on PATH ({argv[0]} was not found), so no session was started"
    with tempfile.TemporaryDirectory() as where:
        clone = probe_clone(ctx["root"], where)
        env = dict(os.environ)
        if top and not env.get(loop_paths.ENV_SPECS):
            env[loop_paths.ENV_SPECS] = top
        if os.environ.get(project_run.PROBE_OUT):  # the attempt is recorded before it runs: counted even if cut off
            project_run.write_atomic(os.environ[project_run.PROBE_OUT], "")
        code, out = run(argv, clone, ctx["timeout"], env)
        loop_paths.rmtree(clone, ignore_errors=True)
    if code is not None and os.environ.get(project_run.PROBE_OUT):  # what it reported, counted pass or fail
        project_run.write_atomic(os.environ[project_run.PROBE_OUT], out or "")
    if code is None:
        return "fail", f"{argv[0]} did not run a session ({out}); a person must check the agent tool starts headless"
    if REFUSED in out.lower():
        return "pass", f"{argv[0]} ran a non-interactive session and the gate's hook refused the probe command"
    return "fail", (f"{argv[0]} ran a session (exit {code}) but the gate's refusal did not appear in its output; "
                    "a person must check that the plugin and its hook are installed in this agent")


CHECKS = (
    (1, "approval", check_approval), (2, "repo", check_repo), (3, "specs repo", check_specs),
    (4, "default branch", check_default_branch), (5, "CI", check_ci), (6, "commands", check_commands),
    (7, "programs", check_programs), (8, "keys", check_keys), (9, "guardrails", check_guardrails),
    (10, "git hooks", check_hooks), (11, "agent", check_agent), (12, "sensitive paths", check_sensitive),
    (13, "budget", check_budget),
)


REPO_CHECKS = (2, 3, 5, 6)


def run_checks(ctx, out=sys.stdout):
    """Run every check (only the repository checks, before any approval, when ctx has repo_only), print one line
    each, and return the statuses in order."""
    found = []
    for number, name, function in CHECKS:
        if ctx.get("repo_only") and number not in REPO_CHECKS:
            continue
        if not ctx.get("repo_only") and number in GATED and found and found[0] != "pass":
            status, message = "fail", NOT_RUN
            print(f"{status:<7} {number:>2} {name}: {message}", file=out)
            found.append(status)
            continue
        try:
            status, message = folder_context.swap(ctx, number, function)(ctx)
        except (OSError, subprocess.SubprocessError) as error:
            status, message = "fail", f"could not run ({type(error).__name__}); a person must run this check by hand"
        print(f"{status:<7} {number:>2} {name}: {message}", file=out)
        found.append(status)
        extra = ctx.pop("after", None)
        if extra:
            print(f"{extra[0]:<7} {number:>2} {name}: {extra[1]}", file=out)
            found.append(extra[0])
    return found


def main(argv=None):
    """Run the checks; exit 0 when every one passes or skips, 1 when any fails, 2 when they could not run."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("words", nargs="*", help="[check | repo] [project folder]; found from the repo if omitted. "
                                                 "repo runs only the repository checks (2, 3, 5, 6), which need no "
                                                 "approval or backlog: intake runs it before it writes the backlog")
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--specs", help="use this specs repo instead of the saved one")
    parser.add_argument("--gh", default="gh", help="the gh command line")
    parser.add_argument("--agent", help="the agent tool whose headless command is probed (default: from preflight.md)")
    parser.add_argument("--agent-command", help="probe with this command line; __PROMPT__, __ALLOWED__ and __MODE__ "
                                                "stand in (strict needs __MODE__)")
    parser.add_argument("--timeout", type=int, default=project_run.COMMAND_SECONDS,
                        help="seconds a command or the probe session may take")
    args = parser.parse_args(argv)
    mode = args.words[0] if args.words[:1] in (["check"], ["repo"]) else "check"
    words = args.words[1:] if args.words[:1] in (["check"], ["repo"]) else args.words
    if len(words) > 1:
        parser.error("at most one project folder")
    if mode == "repo" and (gate_unread.item_session() or os.environ.get("ENGINEERING_LOOP_ALLOWED")):
        print("error: preflight.py repo runs the commands preflight.md names with no approval, so it runs only at "
              "intake, in the person's own session, never in an item session", file=sys.stderr)
        return 2
    try:
        ctx = build_context(args, words)
        ctx["repo_only"] = mode == "repo"
        found = run_checks(ctx)
        for line in folder_context.report(ctx, report_rules, token_rights, separation_lines):
            print(line)
    except CouldNot as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"preflight: {found.count('pass')} pass, {found.count('fail')} fail, {found.count('skipped')} skipped")
    return 1 if "fail" in found else 0


if __name__ == "__main__":
    sys.exit(main())
