"""The models a direct run was given, kept in the run's own state, never in the person's settings file.

Usage: python run_models.py record SPEC_DIR --model-explore M --model-write M --model-review M --model-lead M
       python run_models.py show SPEC_DIR

`record` needs all four groups (flags given now replace what an earlier record held) and writes
SPEC_DIR/.run/models.json, as project_step.py start records a project's answers in status.json.
`record` checks that each value is a model name, not that the person gave it: the agent records only what the person
answered, and nothing here enforces that (an instruction, `skills/rules/models.md`).
`show` prints the recorded answers, one `--model-[group] [name]` flag per group, or exits 1 when none were recorded.
"""
import argparse
import json
import os
import sys

import model_choice
from loop_md import console_replace, write_atomic
from project_run_base import Refused

NAME = os.path.join(".run", "models.json")


def path_of(spec_dir):
    """Return the file a run's models are recorded in."""
    return os.path.join(spec_dir, NAME)


def load(spec_dir):
    """Return the recorded answers, or {} when none were recorded or the file is not a mapping of names."""
    try:
        with open(path_of(spec_dir), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return model_choice.clean(data) if isinstance(data, dict) else {}


def record(args):
    """Record the models named on the command line over any earlier record; return the exit code."""
    try:
        models = model_choice.require({**load(args.spec_dir), **model_choice.clean(model_choice.from_args(args))},
                                      "this run")
    except Refused as refusal:
        print(f"models: REFUSED ({refusal})")
        return 1
    os.makedirs(os.path.dirname(path_of(args.spec_dir)), exist_ok=True)
    write_atomic(path_of(args.spec_dir), json.dumps(models, indent=2, sort_keys=True) + "\n")
    print("models: recorded " + " ".join(f"{group} {models[group]}" for group in model_choice.ALL))
    return 0


def show(args):
    """Print the recorded models as flags; return 1 when the run has none."""
    models = load(args.spec_dir)
    if not all(group in models for group in model_choice.ALL):
        print("models: none recorded for this run; ask the person and run record")
        return 1
    try:
        models = model_choice.require(models, "this run")  # the file may be edited by hand: check what is printed
    except Refused as refusal:
        print(f"models: REFUSED ({refusal}); ask the person and run record")
        return 1
    print(" ".join(f"--model-{group} {models[group]}" for group in model_choice.ALL))
    return 0


def main(argv=None):
    """Run the record or show command."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("record", help="record the person's model for each group in this run's own state")
    writer.add_argument("spec_dir")
    model_choice.add_flags(writer)
    writer.set_defaults(run=record)
    reader = commands.add_parser("show", help="print the models recorded for this run")
    reader.add_argument("spec_dir")
    reader.set_defaults(run=show)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
