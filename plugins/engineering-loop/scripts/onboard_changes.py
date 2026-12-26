"""What the person changes on the card before a setup: checked, and only the changed lines shown again."""
import os
import re
import shlex
import shutil

import interpreter
import lean_setup
import loop_paths
import onboard_card
import onboard_detect
import onboard_short
import onboard_suites
import records_place
import records_setup
from loop_md import clean_text

FLAGS = {"notes": "--notes", "test_command": "--test-command", "git_hooks": "--git-hooks"}
# what stands for an answer still to come
ASKED = {"notes": "[folder]", "test_command": onboard_short.PLACE, "git_hooks": "[yes or no]"}
SAME = "That is what the card says already."
SHELL = {"cd", "test", "[", "true", "false", "exit", "set", "export", "source", ".", "exec", "eval", "if", "for", "("}


def folder_of(repo, value):
    """Return a named folder as a real path, read from the project's folder."""
    return os.path.realpath(os.path.join(repo, os.path.expanduser(value)))


def nearest(path):
    """Return the nearest part of a path that is there."""
    while not os.path.lexists(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return path


def writable(folder):
    """Say whether a folder can be written; where the system does not tell (Windows), setup finds out and undoes all."""
    return os.access(folder, os.W_OK | os.X_OK)


def folder_problem(repo, value, full=False):
    """Return why the notes cannot go to a folder, or ''."""
    if not value.strip() or value == ASKED["notes"]:
        return "no folder was named"
    path, root = folder_of(repo, value), loop_paths.production_root(repo) or os.path.realpath(repo)
    if records_place.own_place(path, records_place.main_root(root)):
        if full:
            return "the full path keeps its notes outside the project"
        folder, why = records_setup.chosen(root, None, loop_paths)
        return "" if folder == path else f"{path} cannot hold them here: " + (
            {"taken": "the loop can't recognise it as its own", "copy": "it holds the same notes as another project's",
             "shown": "the project's .gitignore would put them into its commits"}.get(
                why, "this is your home folder or holds the loop's own"))
    if loop_paths.is_home_or_records(path):
        return f"{path} is the loop's own folder"
    if problem := records_place.refused(path, root):
        return problem
    there = nearest(path)
    if not os.path.isdir(there):
        return f"{there} is not a folder"
    if problem := records_setup.unfit(path):
        return problem
    top = loop_paths.production_root(there)
    if top and not records_place.same(top, path):
        return f"{path} is inside another git repository ({top})"
    return "" if writable(there) else f"{there} cannot be written"


def command_problem(repo, value):
    """Return why a line cannot be the test command, or ''. Only a first word that is plainly a program is looked up."""
    if value == onboard_short.PLACE or not value.strip():
        return f"`{onboard_short.PLACE}` marks where the command goes and is none itself"
    if re.search(r"[\n\r`]", value):
        return "a test command is one line without a backtick"
    if value == onboard_short.NO_TESTS:
        return ""
    try:
        words = [word for word in shlex.split(value) if not re.match(r"[A-Za-z_]\w*=", word)]
    except ValueError:
        return f"`{clean_text(value)}` has a quote that does not end"
    first = words[0] if words else ""
    if not re.fullmatch(r"[\w./~+-]+", first) or first in SHELL:
        return ""
    found = shutil.which(first) or os.path.exists(os.path.join(repo, os.path.expanduser(first)))
    return "" if found else f"`{first}` was not found on this machine"


def problems(repo, wishes, hooks_fit, full=False):
    """Return {change: why it cannot be carried out}. `hooks_fit`: the project has no git hooks of its own; `full`: for
    the full path."""
    found = {}
    if "notes" in wishes:
        found["notes"] = folder_problem(repo, wishes["notes"], full)
    if "test_command" in wishes:
        found["test_command"] = command_problem(repo, wishes["test_command"])
    if (hooks := wishes.get("git_hooks")) not in (None, "yes", "no"):
        found["git_hooks"] = "git hooks: the answer is yes or no"
    elif hooks == "yes" and not hooks_fit:
        found["git_hooks"] = "the project has git hooks of its own, which the loop never writes over"
    if wishes.get("test_command") and not found.get("notes") and wishes.get("notes") and kept(repo, wishes["notes"]):
        found["test_command"] = "that folder holds this project's settings already, and they name the tests"
    return {key: why for key, why in found.items() if why}


def kept(repo, folder):
    """Return the settings file of this project a folder holds already, or ''."""
    try:
        settings = loop_paths.locate(repo, folder_of(repo, folder))["settings"]
    except loop_paths.NotSet:
        return ""
    return settings if os.path.isfile(settings) else ""


def applied(repo, wishes, project, full=False):
    """Return (the plan, the test commands, their form on the card) with the changes in; nothing is made."""
    plan = lean_setup.planned(repo, project, full)
    found = [one["command"] for one in onboard_short.candidates(plan["root"])]
    form = "tests" if found else "tests_ask"
    if "notes" in wishes:
        folder = folder_of(repo, wishes["notes"])
        if not records_place.same(folder, plan["specs"]):
            plan.update(specs=folder, why="named")
        if kept(repo, wishes["notes"]):
            return {**plan, "hooks": False, "kept": True}, [], "tests_kept"
    if wishes.get("git_hooks") == "no" and plan["hooks"]:
        plan.update(hooks=False, asked_none=True)
    chosen = wishes.get("test_command") or (found[0] if found else "")
    if chosen == onboard_short.NO_TESTS:
        return plan, [], "tests_none"
    if chosen and chosen not in found:
        form = "tests_typed"
    more = [one["command"] for one in onboard_suites.left_out(plan["root"], [chosen])] if chosen else []
    return plan, [chosen, *more] if chosen else [], form


def run_by_setup(plan, tests, form, full):
    """Return every command setup runs in the project's folder. The short setup (not `full`) runs the tests the card
    names, but none the person typed, and the lint command; `--first-run --try-commands` runs what is detected."""
    if plan.get("kept"):
        return []
    found = onboard_detect.commands(plan["root"])
    lint = [found["lint"]["command"]] if "lint" in found else []
    if full:
        unit = found.get("unit")
        return [*([unit["command"], *(one["command"] for one in unit.get("more", []))] if unit else []), *lint]
    if form == "tests_ask":  # the answer is to come: any of these may run beside it
        return [*(one["command"] for one in onboard_suites.offered(plan["root"])), *lint]
    return [*tests[1 if form == "tests_typed" else 0:], *lint]


def difference(old, new):
    """Return the lines of a changed card that the first one did not have, with the question."""
    ask = new[-1]
    lines = [line for line in new[:-1] if line and line not in old]
    return [*(lines or [SAME]), "", ask]


def words(wishes, notes="--notes"):
    """Return the changes as words of a command line; `notes`: the flag for the folder there."""
    return [word for key, value in wishes.items()
            for word in (notes if key == "notes" else FLAGS[key], shlex.quote(value))]


def open_words(wishes, wrong):
    """Return the changes as words with each one that could not be carried out left open for the person's answer."""
    return words({key: ASKED[key] if key in wrong else value for key, value in wishes.items()})


def setup_words(repo, wishes):
    """Return the words the changes add to the setup line."""
    full = {**wishes, "notes": folder_of(repo, wishes["notes"]).replace("\\", "/")} if "notes" in wishes else wishes
    return words(full, "--specs")


def link_command(folder):
    """Return the command that takes a folder which holds this project's settings already."""
    return interpreter.script_command(os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.py"),
                                      "set --specs", interpreter.path_word(folder.replace("\\", "/")))


def card_lines(repo, name, project, wishes, full=False, limits=None):
    """Return (the plan, the card's lines or, with changes, only the changed ones)."""
    note = lean_setup.gone(repo)
    plan, tests, form = applied(repo, {}, project, full)
    first = onboard_card.card(repo, name, plan, tests, full, note, limits, form,
                              run_by_setup(plan, tests, form, full))
    if not wishes:
        return plan, first
    plan, tests, form = applied(repo, wishes, project, full)
    note = "" if plan["why"] == "named" else note
    return plan, difference(first, onboard_card.card(repo, name, plan, tests, full, note, limits, form,
                                                     run_by_setup(plan, tests, form, full)))
