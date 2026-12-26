"""What a lean run says of a project before it starts: no setup yet, or no remote."""
import os

import gate_hook_write
import gate_hooks
import lean_open
import loop_paths
import onboard_short
import records_place
import records_setup
from gate_base import CannotCheck, git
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


def own_hooks(root):
    """Say whether the project has git hooks of its own, which the loop never writes over."""
    try:
        folder = gate_hooks.hooks_folder(root)
    except CannotCheck:
        return True  # the project's settings name another folder for them
    return any(gate_hook_write.own_hook_state(os.path.join(folder, name)) == "foreign"
               for name in gate_hooks.HOOK_CHECKS)


def planned(repo, project):
    """Return what setup would use: a folder saved for the project while it is there, else the default place."""
    known = bool(loop_paths.configured(repo))
    specs = loop_paths.locate(repo)["specs"] if known else None
    plan = project(repo, specs if specs and os.path.isdir(specs) else None, git_init=True)
    plan["hooks"] = not (plan["is_repo"] and own_hooks(plan["root"]))
    return {**plan, "why": "saved"} if plan["specs"] == specs else plan


def elsewhere(repo, folder):
    """Say whether a folder named for the notes is another one than setup would take by itself."""
    import onboard
    return not records_place.same(os.path.realpath(os.path.join(repo, os.path.expanduser(folder))),
                                  os.path.realpath(planned(repo, onboard.project)["specs"]))


def changed_after(repo, wishes):
    """Return why the card's changes do nothing once the project is set up, or ''; its own folder again is none."""
    if not wishes:
        return ""
    paths = loop_paths.locate(repo)
    folder = os.path.realpath(os.path.join(repo, os.path.expanduser(wishes.get("notes") or paths["specs"])))
    if set(wishes) == {"notes"} and records_place.same(folder, os.path.realpath(paths["specs"])):
        return ""
    settings = paths["settings"].replace("\\", "/")
    return (f"this project is set up already; its commands are changed in {settings}, and another folder for the notes "
            "is taken with `loop_paths.py set --specs <folder>`")


def setup_offer(repo, name, wishes):
    """Return (the card's lines, the one setup command, who git misses, {change: why it cannot be}) for a project with
    no setup. `wishes`: what the person changes on the card."""
    import onboard
    import onboard_changes
    stopped = onboard.platform_stop()
    if stopped:
        stop(stopped)
    try:
        fit = planned(repo, onboard.project)["hooks"]
        wrong = onboard_changes.problems(repo, wishes, fit)
        if wrong:
            return [], "", "", wrong
        plan, lines = onboard_changes.card_lines(repo, name, onboard.project, wishes)
        if plan["is_repo"] and (old := records_setup.old_notes(plan["root"], loop_paths)):
            lines = [*lines, "", old]
    except (onboard_short.onboard_make.StepFailed, loop_paths.NotSet) as error:
        raise lean_open.Refused(f"setup cannot start: {error}") from error
    unnamed = onboard_short.NO_IDENTITY if onboard_short.no_identity(plan["root"], plan["specs"]) else ""
    if plan.get("kept"):
        return lines, onboard_changes.link_command(plan["specs"]), unnamed, {}
    command = onboard_short.setup_command(plan["root"], plan["hooks"], "test_command" not in wishes)
    more = {key: value for key, value in wishes.items() if key != "git_hooks"}
    return lines, " ".join([command, *onboard_changes.setup_words(repo, more)]), unnamed, {}
