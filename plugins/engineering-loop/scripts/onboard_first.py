"""The first-run commands of onboard.py: `detect` and the `--first-run` flag of `run` (the work is onboard_detect's)."""
import sys

import model_choice
import onboard_detect
import onboard_make as make
import onboard_short


def models_given(args, models, groups):
    """Return (the groups this setup needs, the models to write, those of the needed groups nobody named). --short
    needs write, review and lead, explores with the writing model unless one is named, and implies --first-run."""
    needed = ("write", "review", "lead") if args.short else groups
    if args.short and args.no_models:  # the lean path: the Models line stays unanswered, lean.json decides
        args.first_run = True
        return needed, {group: "unset" for group in groups}, []
    if args.short:
        args.first_run = True
        models = {**models, "explore": models["explore"] or models["write"]}
    absent = [group for group in needed if (models[group] or "").strip().lower() in ("", "inherit", "unset")]
    if args.short:
        absent += [group for group in groups
                   if group not in absent and not model_choice.VALUE.fullmatch(models[group] or "")]
    return needed, models, absent


def tokens(args):
    """Return the token limit of a run: the person's own word, else a cap with --first-run, else none (as before)."""
    return args.tokens or (str(onboard_detect.table()["first_run_tokens"]) if args.first_run else "none")


def detected(plan, args):
    """Return what --first-run found (the commands run only with --try-commands), printed; None without --first-run.
    With --short the test and lint commands run once, the yes to the setup message being the yes to run them."""
    if args.short:
        return onboard_short.detected(plan, args)
    if not args.first_run:
        return None
    found = onboard_detect.detect_and_say(plan["root"], plan["branch"], args.try_commands)
    if args.test_command:  # the person's own word: saved unrun, and the run is the first to run it
        found["commands"]["unit"] = {"command": args.test_command, "source": "the person's answer", "state": "unrun",
                                     "said": "not run by setup"}
    return found


def add(commands, run_parser, project):
    """Add `detect` to the parser's commands and `--first-run` to `run`; `project` is onboard.py's own folder reader."""
    def detection(args):
        """Say what setup works out itself, the permissions it will ask for and what is left to ask; makes nothing."""
        try:
            plan = project(args.repo, git_init=True)
        except make.StepFailed as error:
            print(f"onboard: stopped: {error}", file=sys.stderr)
            return 2
        branch = make.default_branch(plan["root"]) if plan["is_repo"] else "main"
        print(onboard_detect.explain(onboard_detect.detect(plan["root"], branch, args.try_commands), args.models_given))
        return 0
    det = commands.add_parser("detect", help="say what setup can work out itself and what it must still ask")
    det.add_argument("--models-given", action="store_true", help="the person already named the four models")
    det.add_argument("--try-commands", action="store_true", help="run the detected test and lint commands once (only "
                     "after the person said yes: they come from the repo's own files)")
    det.set_defaults(run=detection)
    run_parser.add_argument("--first-run", action="store_true", help="detect the repo's commands (each test and lint "
                            "command is run once), mark each default as changeable, default the specs to a local repo")
    run_parser.add_argument("--try-commands", action="store_true", help="with --first-run, run each detected test and "
                            "lint command once (only after the person said yes)")
    run_parser.add_argument("--short", action="store_true", help="the short setup: --model-write, "
                            "--model-review and --model-lead are needed; implies --first-run; runs the tests once")
    run_parser.add_argument("--no-models", action="store_true", help="with --short: ask for no model and write none")
    run_parser.add_argument("--test-command", help="the command that runs the tests")
    run_parser.add_argument("--save-failing", action="store_true", help="with --short: save the test command though "
                            "it fails today (the person saw the result and said so)")
    return det
