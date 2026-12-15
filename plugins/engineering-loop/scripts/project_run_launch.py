"""Which permission mode word a session is recorded with: the driver's own, or unset for a custom command."""
from loop_md import split_command
from project_run_base import Refused

UNSET = "unset"  # recorded for a session whose custom command takes no mode word: the driver did not set its mode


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
