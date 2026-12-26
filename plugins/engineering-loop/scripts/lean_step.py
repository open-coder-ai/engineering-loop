"""The one command of a lean run: `next [name]` prints the next step, `status` says where the run stands."""
import argparse
import sys

import lean_beside
import lean_commands
import lean_drop
import lean_lost
import lean_lost_place
import lean_modules
import lean_next
import lean_open
import lean_runs
import lean_setup
import lean_show
import lean_told
import lean_wish
import loop_paths
import model_choice
import records_start
from gate_base import CannotCheck
from loop_md import console_replace, read_text

NEW = "new-task"  # the name a refused call offers, so that its NEXT line runs as printed


def parser():
    """Return the parser of the three commands."""
    made = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = made.add_subparsers(dest="command", required=True)
    step = commands.add_parser("next", help="do the program's work of this step and print the next one")
    status = commands.add_parser("status", help="say where the run stands, changing nothing")
    drop = commands.add_parser("drop", help="end a run without finishing it; its uncommitted files are saved")
    drop.add_argument("name", help="the run's name")
    for sub in (step, status, drop):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    step.add_argument("name", nargs="?", help="the feature's name: lowercase letters, digits and hyphens")
    step.add_argument("--issue", type=int, help="the request is this GitHub issue")
    step.add_argument("--care", action="store_true", help="have one reader read the change")
    step.add_argument("--full", action="store_true", help="take the full path instead")
    step.add_argument("--no-questions", action="store_true", help="ask the person nothing")
    step.add_argument("--model-write", help="the model that builds")
    step.add_argument("--model-review", help="the model that reads")
    step.add_argument("--notes", help="before setup, a change of the card: another folder for the loop's notes")
    step.add_argument("--test-command", help="before setup, a change of the card: another test command, or none")
    step.add_argument("--git-hooks", help="before setup, a change of the card: yes or no")
    step.add_argument("--moved", action="store_true", help="the person says this project was moved here, not copied")
    step.add_argument("--refused", action="store_true", help="git or gh refused the line this step printed")
    step.add_argument("--wish", action="store_true", help="the person changed their wish: write the points again")
    return made


def refusal(why, name):
    """Return the step of a refused call."""
    return 1, f"Refused: {why}.\nDO: tell the person.\nNEXT: {lean_open.q('next', name)}"


def given_flags(args):
    """Return the run's flags this call names."""
    given = {name: getattr(args, name) for name in lean_open.FLAG_NAMES}
    for group in ("write", "review"):
        value = given[f"model_{group}"]
        if value and not model_choice.VALUE.fullmatch(value):
            raise lean_open.Refused(f"{value!r} is not a model name")
    return given


def wishes_of(args):
    """Return what the person changes on the setup card."""
    return {key: getattr(args, key) for key in ("notes", "test_command", "git_hooks") if getattr(args, key) is not None}


def words_of(given):
    """Return the flags as words of a command line."""
    words = []
    for name, value in given.items():
        if value:
            flag = "--" + name.replace("_", "-")
            words += [flag] if value is True else [flag, str(value)]
    return words


def next_step(args):
    """Open the run when there is none, then return (exit code, the step)."""
    import lean_record
    if args.full:
        return 0, lean_show.text("full") + "\nNEXT: /engineering-loop:run --full"
    repo = lean_open.top(args.repo)
    name = args.name or (f"issue-{args.issue}" if args.issue else lean_open.feature_of(repo))
    half = lean_beside.unfinished(repo, name or NEW)  # at every step, before anything is read off the tree
    if half:
        return 1, half
    unnamed = not name and (lean_setup.setup_needed(repo) or not lean_runs.open_runs(repo))
    if unnamed or name and not loop_paths.FEATURE_NAME.match(name):
        return refusal("give the run a name of 3 to 48 lowercase letters, digits and hyphens", NEW)
    stopped = lean_open.setup_stop(repo)
    if stopped:
        return refusal(stopped, name or NEW)
    given, wishes = given_flags(args), wishes_of(args)
    if asked := records_start.doubt(repo, lambda *more: lean_open.q("next", name, *words_of(given), *more)):
        if args.moved:
            records_start.moved_here(repo)
        elif not wishes:
            return 1, asked
        wishes = {} if set(wishes) == {"notes"} and not lean_setup.elsewhere(repo, wishes["notes"]) else wishes
    back, lost = lean_lost.back(repo, name)
    if lean_setup.setup_needed(repo):
        return lean_show.setup(repo, name, words_of(given), wishes, lost)
    if back:
        print(back)
    came, unfit = records_start.begin(repo)
    if unfit:
        return refusal(unfit, name)
    if came:
        print(came)
    if set_up := lean_setup.changed_after(repo, wishes):
        return refusal(set_up, name)
    nothing = lean_runs.before_next(repo, args)
    if nothing:
        return nothing
    paths = loop_paths.locate(repo)
    spec = loop_paths.feature_dir(paths, name)
    text = read_text(paths["settings"])  # read once: the step goes by this text, whatever becomes of the file
    seen, changed = lean_commands.compare(repo, paths["settings"], name, text,
                                          spec and lean_record.get(spec, "settings"))
    if changed:  # before anything goes by a line of the file
        return 1, changed
    ended = "" if args.wish else lean_beside.over(repo, name)  # a wish is answered on the run's branch
    if ended:
        return 0, ended
    beside = lean_beside.stopped(repo, name)  # before anything is made or switched
    if beside:
        return 1, beside
    if args.wish and not (spec and lean_record.is_lean(spec)):
        return refusal(f"there is no run named {name} to give a new wish to", name)
    before = None
    if spec and lean_record.is_lean(spec):
        before = lean_open.resume(repo, spec, given)
    else:
        stood = lean_beside.standing(repo)
        lean_open.open_run(repo, name, given)
        lean_beside.keep_cut(repo, name, stood)
    lean_lost.keep_settings(loop_paths.feature_dir(paths, name), text)
    ctx = lean_open.load(repo)
    lean_open.ensure_request(ctx)
    if touched := lean_modules.changed(ctx):
        why = (f"files inside the submodule {', '.join(touched)} changed during the run, and a small run cannot commit "
               "inside a submodule. Have them put back as they were; or end the run with "
               f"`lean_step.py drop {name}`")
        return refusal(why, name)
    ctx.refused = args.refused  # of this call alone: never one of the run's flags
    lean_told.owe(ctx, [line for line in back.splitlines() if not line.startswith("DO:")])
    code, said = lean_wish.open_again(ctx) if args.wish else lean_next.advance(ctx, before)
    lean_commands.remember(repo, paths["settings"], text)  # only once they are printed
    lean_lost_place.noted(repo)
    if seen:
        said = f"{seen}\nDO: show the person these lines, once.\n{said}"
    return code, said


def status(args):
    """Return where the run stands."""
    import lean_record
    repo = lean_open.top(args.repo)
    half = lean_beside.unfinished(repo, lean_open.feature_of(repo) or NEW)
    if half and not lean_open.feature_of(repo):  # a rebase stands on no branch
        return 0, half
    lost = lean_lost.gone(repo, lean_open.feature_of(repo))
    if lost:
        return 0, lost
    listed = lean_runs.status(args.repo)
    if listed:
        return 0, listed
    ctx = lean_open.load(args.repo)
    over = lean_beside.said_over(ctx.spec, ctx.feature)
    if over:
        return 0, over
    held = {name: lean_record.get(ctx.spec, name) for name in ("step", "tries")}
    said = half.splitlines()[0] + "\n" if half else ""
    run = f"Run {ctx.feature} on {ctx.branch}: step {held['step'] or 'points'}, {held['tries'] or 0} fix tries."
    return 0, f"{said}{run}\nNEXT: {lean_show.again_line(ctx)}"


def main(argv=None):
    """Run one command; exit 0 when a step was printed, 1 when refused, 2 when it could not check."""
    console_replace()
    args = parser().parse_args(argv)
    try:
        if args.command == "drop":
            lost = lean_lost.gone(lean_open.top(args.repo), args.name, folder=True)
            code, said = (1, lost) if lost else lean_drop.drop(args.repo, args.name)
        else:
            code, said = status(args) if args.command == "status" else next_step(args)
    except (lean_open.Refused, model_choice.Refused) as why:
        code, said = refusal(why, args.name or NEW)
    except (CannotCheck, loop_paths.NotSet, loop_paths.Ambiguous, OSError) as error:
        print(f"error: could not check: {error}", file=sys.stderr)
        return 2
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
