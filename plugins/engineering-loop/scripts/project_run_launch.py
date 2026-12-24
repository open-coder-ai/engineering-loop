"""What holds before a session is launched, and the permission mode word it is recorded with."""
import shutil

import preflight_settings
from loop_md import split_command
from project_run_base import Refused, Stopped

UNSET = "unset"  # recorded for a session whose custom command takes no mode word: the driver did not set its mode


def refuse_without_agent(ctx):
    """Raise Refused when no item session could or may start: no agent program on the path (preflight only says
    skipped), or committed agent settings nobody accepted."""
    import project_run as run  # the driver's own reader of headless.json
    override = ctx["agent_command"]
    program = split_command(override)[0] if override else run.headless_entry(ctx["agent"])["command"][0]
    if shutil.which(program) is None:
        raise Refused(f"no agent tool on the path: {program} was not found, so no item session could start; install "
                      "it, or name the command with --agent-command")
    stopped = preflight_settings.settings_stop(ctx["production"])
    if stopped:
        raise Refused(stopped)


def check_settings(ctx):
    """Raise Stopped when the checkout a session would start in holds settings nobody accepted: a merge may have
    changed them since the start."""
    folder = ctx.get("work") or ctx.get("production")  # a context that names neither has no checkout to read
    stopped = folder and preflight_settings.settings_stop(folder)
    if stopped:
        raise Stopped(stopped, "a person to accept the settings or remove them, then resume")


def vendor_modes(agent):
    """Return the agent's permission mode words from headless.json, {} when it has none."""
    import project_run as run  # the driver's own reader of headless.json (a test may point it elsewhere)
    entry = (run.read_json(run.HEADLESS) or {}).get(agent)
    modes = entry.get("permission_modes") if isinstance(entry, dict) else None
    return modes if isinstance(modes, dict) else {}


def launch_mode(agent, override, permissions):
    """Return the mode a session is recorded in: the one asked for, or UNSET for a custom command with no __MODE__.

    Raise Refused when strict is asked of a custom command that takes no mode word, or of an agent with no word for
    it: the driver could not set the mode, so the record would claim what it never set.
    """
    if not override:
        return permissions
    carries = any("__MODE__" in word for word in split_command(override))
    if carries and permissions in vendor_modes(agent):
        return permissions
    if permissions == "strict":
        raise Refused(f"--agent-command cannot run 'Permissions: strict' unless it takes __MODE__, and the agent "
                      f"{agent!r} has a word for strict: the driver could not set the mode it would record; add "
                      "__MODE__ to the command, or drop the override")
    return UNSET
