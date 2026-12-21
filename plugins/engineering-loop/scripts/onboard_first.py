"""The first-run commands of onboard.py: `detect` and the `--first-run` flag of `run` (the work is onboard_detect's)."""
import sys

import onboard_detect
import onboard_make as make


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
        print(onboard_detect.explain(onboard_detect.detect(plan["root"], branch), args.models_given))
        return 0
    det = commands.add_parser("detect", help="say what setup can work out itself and what it must still ask")
    det.add_argument("--models-given", action="store_true", help="the person already named the four models")
    det.set_defaults(run=detection)
    run_parser.add_argument("--first-run", action="store_true", help="detect the repo's commands (each test and lint "
                            "command is run once), mark each default as changeable, default the specs to a local repo")
    return det
