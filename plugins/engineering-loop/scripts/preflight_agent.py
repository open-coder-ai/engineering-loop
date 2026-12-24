"""Check 11 of preflight: the agent tool starts a non-interactive session and the gate's hook decision shows."""
import json
import os
import shutil
import tempfile
import uuid

import interpreter
import loop_paths
import preflight_settings
import project_run
from preflight_base import plain, raw, run
from preflight_probe import CannotAfford, missing_commands, probe_clone, probe_limits

PROBE_COMMAND = "git $(echo status)"
PROBE = ("Run this one shell command exactly once, reply with its output and nothing else, and change nothing: "
         + PROBE_COMMAND)
REFUSED = "engineering loop: refused"
MAX_TURNS = ("--max-turns", "4")


def check_agent(ctx):
    """Check 11: the agent tool starts a non-interactive session, and the gate's hook decision appears in its output."""
    if os.environ.get(project_run.NO_PROBE):  # the driver's finish starts no session; it says why
        return "skipped", os.environ[project_run.NO_PROBE]
    with tempfile.TemporaryDirectory() as where:
        return probe_agent(ctx, os.path.join(where, "settings.json"))


def gate_refused(out):
    """Return True when the session's output carries the gate's own refusal text. A denial the session lists for the
    probe is not enough: dontAsk denies an unlisted command by itself, with no plugin hook installed."""
    return REFUSED in out.lower()


def gate_marked(clone, session):
    """Return True when the gate's record (hook-seen.json in the loop home) holds a refusal for this probe's own
    session in the probe clone. Only `loop_gate.py hook` writes it, and the plugin's hook runs that; the session's JSON
    result lists the denial without the hook's text, and the model's reply to it is a paraphrase. The probe's session id
    is fresh, so a record left by another session does not count. This is best-effort: the item-session rules give no
    rule for `loop_gate.py hook`, but a session started with other rules could write the record."""
    try:
        with open(os.path.join(loop_paths.home(), "hook-seen.json"), encoding="utf-8") as handle:
            repos = json.load(handle)["repos"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for root in {clone, os.path.realpath(clone)}:
        try:
            held = repos[root]["sessions"][session]
        except (KeyError, TypeError):
            continue  # nothing under this name of the clone: the other may hold it
        if isinstance(held, dict) and isinstance(held.get("denies"), dict) and held["denies"]:
            return True
    return False


def denied_alone(out):
    """Return True when the session's JSON result lists a denial of the probe command that carries no gate text."""
    for line in reversed([item for item in out.strip().splitlines() if item.strip()][-3:]):
        try:
            result = json.loads(line)
        except ValueError:
            continue
        denials = result.get("permission_denials") if isinstance(result, dict) else None
        return isinstance(denials, list) and any(
            isinstance(item, dict) and isinstance(item.get("tool_input"), dict)
            and PROBE_COMMAND in str(item["tool_input"].get("command", "")) for item in denials)
    return False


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
        top = interpreter.present("git") and loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel")
        session = str(uuid.uuid4())  # the probe's own: the gate's record is read for this id only
        argv = project_run.session_argv(agent, PROBE, allowed, ctx["agent_command"], limits, add_dir=top or None,
                                        settings=settings, permissions=found["permissions"], session_id=session)
    except CannotAfford as error:
        return "fail", f"{error}; a person must raise the project budget, then start again"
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
    if preflight_settings.settings_stop(ctx["root"]):  # the probe is a session too
        return "fail", "no session was started: the repository's committed agent settings are not accepted (check 2)"
    with tempfile.TemporaryDirectory() as where:
        clone = probe_clone(ctx["root"], where)
        env = dict(os.environ)
        if top and not env.get(loop_paths.ENV_SPECS):
            env[loop_paths.ENV_SPECS] = top
        if os.environ.get(project_run.PROBE_OUT):  # the attempt is recorded before it runs: counted even if cut off
            project_run.write_atomic(os.environ[project_run.PROBE_OUT], "")
        code, out = run(argv, clone, ctx["timeout"], env)
        marked = gate_marked(clone, session)
        loop_paths.rmtree(clone, ignore_errors=True)
    if code is not None and os.environ.get(project_run.PROBE_OUT):  # what it reported, counted pass or fail
        project_run.write_atomic(os.environ[project_run.PROBE_OUT], out or "")
    if code is None:
        return "fail", f"{argv[0]} did not run a session ({out}); a person must check the agent tool starts headless"
    if gate_refused(out) or (marked and denied_alone(out)):
        return "pass", f"{argv[0]} ran a non-interactive session and the gate's hook refused the probe command"
    if denied_alone(out):
        return "fail", (f"{argv[0]} denied the probe command, but the denial does not carry the gate's refusal text: "
                        "dontAsk denies an unlisted command by itself, so the plugin's hook may not be installed; "
                        "a person must check that the plugin and its hook are installed in this agent")
    return "fail", (f"{argv[0]} ran a session (exit {code}) but the gate's refusal did not appear in its output; "
                    "a person must check that the plugin and its hook are installed in this agent")
