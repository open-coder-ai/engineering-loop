"""The card a person reads before the first run in a project, and its three lines before every later one.

Every line is about the run at hand: the real branch, folders and commands, and no step that will not come."""
import json
import os

import loop_paths
import onboard_card_seen as seen
import records_place
import records_setup
from gate_base import git
from loop_md import clean_text, read_text
from onboard_rules import settings_commands

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = ("Unit tests", "Integration tests", "End-to-end tests")  # the settings lines a run runs as tests
OPEN, CLOSE = "--- card ---", "--- end of card ---"  # around the printed card; the person sees neither


def table():
    """Return the card's words."""
    return json.loads(read_text(os.path.join(HERE, "onboard_card.json")))


def filled(text, **slots):
    """Return a text with its __NAME__ marks filled in."""
    for name, value in slots.items():
        text = text.replace(f"__{name.upper()}__", value)
    return text


def coded(text):
    """Return a value as code: one line, no backtick of its own."""
    return "`" + clean_text(str(text)).replace("`", "'") + "`"


def path_shown(path):
    """Return a path as code, with forward slashes."""
    return coded(path.replace("\\", "/"))


def main_branch(repo):
    """Return the project's default branch as setup would write it."""
    import onboard_make  # here: setup's steps load the gate
    return clean_text(onboard_make.default_branch(records_place.main_root(loop_paths.production_root(repo) or repo)))


def place(words, specs, why, root):
    """Return where the notes lie, as the card says it."""
    main = records_place.main_root(root)
    kind = "" if records_place.own_place(os.path.realpath(specs), main) else why or "saved"
    if not kind and os.path.isdir(specs) and not records_setup.left_out(loop_paths, main):
        kind = "shown_now"
    return filled(words["place"][kind], path=path_shown(specs))


def tests_line(words, commands, form):
    """Return the line on the tests: found and run once at the start, typed by the person, or asked for."""
    if form == "tests_typed":
        more = " " + filled(words["tests_more"], tests=" and ".join(map(coded, commands[1:]))) if commands[1:] else ""
        return filled(words[form], tests=coded(commands[0])) + more
    return filled(words[form], tests=" and ".join(map(coded, commands)))


def card(repo, name, plan, commands, full=False, note="", limits=None, form="tests", runs=()):
    """Return the card's lines for a first run. `plan`: onboard.project's; `commands`: its test commands; `note`: words
    after the notes' place; `limits`: (runs, tokens), said on the full path, where they stop a run; `form`: which line
    of the table says the tests; `runs`: every command setup runs in the project's folder."""
    words, rows = table(), table()["rows"]
    end = words["end"] if plan["is_repo"] and git(repo, "remote", check=False) else words["end_no_remote"]
    steps = list(words["full" if full else "light"])
    if not full and form in ("tests_ask", "tests_none"):
        steps[2] = words["light_no_tests"]
    slots = {"branch": f"`loop/{clean_text(name)}`" if name else "`loop/` and a short name", "end": end,
             "main": main_branch(repo) if plan["is_repo"] else "main",
             "place": place(words, plan["specs"], plan["why"], plan["root"]) + note,
             "home": path_shown(loop_paths.home())}
    own = not (plan["hooks"] or plan.get("asked_none") or plan.get("kept"))  # the project's own git hooks stay
    shown = [rows["code"], rows["notes_full" if full else "notes_light"], rows["home"],
             rows["hooks" if plan["hooks"] else "own_hooks" if own else "no_hooks"]]
    lines = [f"**{words['title']}**", "", f"**{words['how']}**"]
    lines += [f"{number}. {filled(step, **slots)}" for number, step in enumerate(steps, 1)]
    lines += ["", "| " + " | ".join(words["table"]) + " |", "|---|---|"]
    lines += [filled("| " + " | ".join(row) + " |", **slots) for row in shown]
    lines += ["", tests_line(words, commands, form)]
    if runs:
        lines.append(filled(words["runs"], folder=path_shown(plan["root"]), commands=", ".join(map(coded, runs))))
    lines += [filled(words["limit"], runs=str(limits[0]), tokens=f"{int(limits[1]):,}")] if full and limits else []
    lines += [words["models"] if full else words["helpers"], "",
              words["change_own_hooks" if own else "change"], "", words["ask"]]
    return lines


def framed(lines):
    """Return the card as printed for the lead: its lines between two marks."""
    return "\n".join([OPEN, *lines, CLOSE])


def again(repo, name, paths, main):
    """Return the three lines before every later run, the last with how to change the settings; `paths`: as
    loop_paths.locate gives them, `main`: the default branch its settings name."""
    words = table()
    commands = settings_commands(paths["settings"], TESTS)
    tests = " and ".join(map(coded, commands)) or "no command is set"
    return [filled(line, branch=f"`loop/{clean_text(name)}`", main=clean_text(main), tests=tests,
                   place=place(words, paths["specs"], "", loop_paths.production_root(repo)),
                   settings=path_shown(paths["settings"]))
            for line in words["again"]]


def for_project(repo):
    """Return where a larger project keeps its records."""
    main = records_place.main_root(loop_paths.production_root(repo) or os.path.realpath(repo))
    beside, name = main + "-specs", os.path.basename(main) + "-specs"
    return [filled(line, path=path_shown(beside), repository=clean_text(name)) for line in table()["project"]]


def command(args, project):
    """The card of a full run, or with --again its three lines, or with --project where a larger project's records
    go. Makes nothing in the project."""
    import lean_open
    import lean_setup
    import onboard_changes
    import onboard_detect
    if args.project:
        print("\n".join(for_project(args.repo)))
        return 0
    if args.again:
        paths = loop_paths.locate(args.repo)
        print("\n".join(again(args.repo, args.name or "[feature]", paths,
                              lean_open.default_branch(paths["settings"]))))
        return 0
    wishes = {key: value for key, value in (("notes", args.specs), ("test_command", args.test_command),
                                            ("git_hooks", args.git_hooks)) if value is not None}
    if stop := records_setup.full_stop(loop_paths, loop_paths.production_root(args.repo)):
        print(f"{stop}\nDO: tell the person, and run that command only on their yes; then print the card again.")
        return 1
    fit = lean_setup.planned(args.repo, project, True)["hooks"]
    if wrong := onboard_changes.problems(args.repo, wishes, fit, True):
        print(f"Nothing was made: {'; '.join(wrong.values())}.\nDO: tell the person and ask for another answer; never "
              "go on with the default by yourself.")
        return 1
    limits = (80, onboard_detect.table()["first_run_tokens"])
    plan, lines = onboard_changes.card_lines(args.repo, args.name, project, wishes, True, limits)
    print(framed(lines))
    if plan.get("kept"):
        print(f"On yes: {onboard_changes.link_command(plan['specs'])}; no other setup is needed")
    elif wishes:
        print("On yes, add to the setup line: " + " ".join(onboard_changes.setup_words(args.repo, wishes)))
    seen.mark()
    return 0


def add(commands, project):
    """Add `card` to onboard.py's commands; `project` is its own folder reader."""
    said = commands.add_parser("card", help="print what a full run does and where things go, for the person to read "
                               "before setup; makes nothing in the project")
    said.add_argument("--name", help="the feature's name, for its branch")
    said.add_argument("--again", action="store_true", help="the three lines before a later run")
    said.add_argument("--project", action="store_true", help="where a project of several features keeps its records")
    said.add_argument("--specs", help="a change: another folder for the notes; the changed lines are printed")
    said.add_argument("--test-command", help="a change: another test command (none: the project has none yet)")
    said.add_argument("--git-hooks", choices=("yes", "no"), help="a change: no git hooks")
    said.set_defaults(run=lambda args: command(args, project))
    return said
