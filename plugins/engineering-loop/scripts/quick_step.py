"""The quick path's stage commands, one per step of a run (skills/quick/SKILL.md).

A script of its own, not subcommands of quick_build.py: the gate imports that one, and the stages name most of the
plugin's scripts.
"""
import argparse
import importlib
import sys

import model_choice
from loop_md import console_replace

STAGES = {"open": "quick_open.open_run", "brief": "quick_flow.brief", "build": "quick_flow.build",
          "red": "quick_flow.red", "lock": "quick_flow.lock", "check-task": "quick_check.check",
          "review": "quick_check.review", "verify": "quick_close.verify", "sealed": "quick_close.sealed",
          "seal": "quick_close.seal",
          "ship": "quick_ship.ship", "ci": "quick_ship.ci",
          "done": "quick_ship.done", "status": "quick_ship.status", "rules": "onboard_short.rules"}


def stage_parser():
    """Return the parser of the stage commands."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    subs = {name: commands.add_parser(name) for name in STAGES}
    for sub in subs.values():
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    subs["open"].add_argument("feature", help="the feature's name: lowercase letters, digits and hyphens")
    subs["open"].add_argument("--issue", type=int, help="the request is this GitHub issue")
    model_choice.add_flags(subs["open"])
    subs["red"].add_argument("--test", action="append", help="a new test, again for each (default: found in the diff)")
    subs["red"].add_argument("--output", help="one test's failing line, where the run's own was not found")
    subs["red"].add_argument("--stub", action="append")
    subs["lock"].add_argument("--also", action="append")
    subs["lock"].add_argument("--pin", action="append")
    subs["check-task"].add_argument("--tests", help="your own run's result line, where the commands cannot run here")
    subs["review"].add_argument("--fix", action="store_true", help="send the blocking findings to the builder")
    for name in ("--reproduced", "--security-routed", "--sent-back"):
        subs["review"].add_argument(name, type=int)
    subs["ci"].add_argument("--run-id", required=True, help="the failed CI run")
    subs["done"].add_argument("--pr", type=int, help="the pull request, else the branch's own")
    subs["done"].add_argument("--ci", choices=("passed", "failed", "not-run", "unknown"), required=True)
    subs["done"].add_argument("--ci-detail")
    subs["done"].add_argument("--left-open")
    return parser


def main(argv=None):
    """Run one stage command; exit 0 when done, 1 when refused, 2 when it could not run."""
    console_replace()
    args = stage_parser().parse_args(argv)
    module, name = STAGES[args.command].split(".")
    code = getattr(importlib.import_module(module), name)(args)
    if args.command in ("brief", "sealed"):
        print(f"{args.command}: exit {code}")  # the lead need not ask the shell
    return code


if __name__ == "__main__":
    sys.exit(main())
