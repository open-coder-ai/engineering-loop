"""What a lean run says of a project before it starts: no setup yet, or no remote."""
import os

import lean_open
import loop_paths
import onboard_short
import onboard_suites
from gate_base import git
from loop_md import stop


def no_remote(repo):
    """Return the sentence for a project that was never pushed anywhere, else ''."""
    if git(repo, "remote").strip():
        return ""
    return " No remote: the run ends with the commits on the branch, without a pull request."


def setup_needed(repo):
    """Say whether the project has no setup for the loop yet."""
    return not onboard_short.set_up(repo)


def gone(repo):
    """Return the words that say the specs folder saved for this project is no longer there, else ''."""
    try:
        paths = loop_paths.locate(repo)
    except (loop_paths.NoSpecs, loop_paths.NotSet):
        return ""
    if paths["source"] != "saved for this repo" or os.path.isdir(paths["specs"]):
        return ""
    return " (the folder saved for this project is gone)"


def setup_offer(repo):
    """Return (specs folder, its test commands as "one` and `other" or '', the one setup command, who git misses) for a
    project with no setup."""
    import onboard
    stopped = onboard.platform_stop()
    if stopped:
        stop(stopped)
    known = bool(loop_paths.configured(repo))
    try:
        specs = loop_paths.locate(repo)["specs"] if known else None
        plan = onboard.project(repo, specs)
    except (onboard_short.onboard_make.StepFailed, loop_paths.NotSet) as error:
        raise lean_open.Refused(f"setup cannot start: {error}") from error
    found = onboard_short.candidates(plan["root"])
    unnamed = onboard_short.NO_IDENTITY if onboard_short.no_identity(plan["root"], plan["specs"]) else ""
    command = onboard_short.setup_command(plan["root"])
    tests = [found[0]["command"]] if found else []
    tests += [one["command"] for one in onboard_suites.left_out(plan["root"], tests)] if tests else []
    return plan["specs"], "` and `".join(tests), command, unnamed
