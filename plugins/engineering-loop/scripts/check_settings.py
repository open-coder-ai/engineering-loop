"""Check the project's settings file for every line a run needs, and print the template's line for each one missing.

Usage: check_settings.py check [--repo REPO] [--specs SPECS] [--file FILE]
       check_settings.py template

`check` is run by setup after it writes the file and by the run skill at step 0, before anything is written. Required
lines: Production repo, Default branch, Merge policy, Models (all four groups named; a group may still be unset, the run
asks for it at step 0b), Commit subjects and Budget per run (--quick: only the lines a quick run reads). Exit 0: the
file has them all. Exit 1: a line is missing or reads wrong; each is printed with the template's own line for it. Exit
2: the file or the specs repo cannot be found. `template` prints the settings template, for a session that cannot
read the plugin folder.
"""
import argparse
import contextlib
import io
import os
import re
import sys

import collect_run_summary_budget
import loop_paths
import interpreter
from loop_md import console_replace

TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "rules", "templates",
                        "config.md")
REQUIRED = ("Production repo", "Default branch", "Merge policy", "Models", "Commit subjects", "Budget per run")
QUICK = ("Production repo", "Default branch", "Budget per run")  # the required lines a quick run reads
GROUPS = ("explore", "write", "review", "lead")
TO_DETECT = "[to detect]"  # a command the session finds by reading the repo; setup writes it so


def edit_hint():
    """Return what to say of a settings file that is there already: a person edits it, then checks it."""
    return f"a person edits it (run `{interpreter.script_command(os.path.abspath(__file__), 'check')}`)"


def undetected(text):
    """Return how many lines of a settings text still read [to detect] (a command not yet found)."""
    return sum(TO_DETECT in row for row in text.splitlines())


def read(path):
    """Return a file's text, or '' when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def line_of(text, label):
    """Return the value of the `- Label:` line of a text with its comment cut off, or None when the line is absent."""
    found = re.search(rf"^\s*[-*]\s*{re.escape(label)}:(.*)$", text, re.MULTILINE)
    return None if found is None else found.group(1).split("<!--")[0].strip()


def template_line(label):
    """Return the template's own line for a label (its comment cut off), or the label alone when it cannot be read."""
    for line in read(TEMPLATE).splitlines():
        if re.match(rf"\s*[-*]\s*{re.escape(label)}:", line):
            return line.split("<!--")[0].rstrip()
    return f"- {label}: ..."


def unnamed_groups(value):
    """Return the groups a Models line does not name: the group, an optional colon or equals sign, then a model."""
    return [g for g in GROUPS if not re.search(rf"\b{g}\b\s*[:=]?\s*\[?[A-Za-z0-9]", value or "", re.IGNORECASE)]


def problems(text, path, labels=REQUIRED):
    """Return a list of (label, what is wrong) for the required lines of a settings file's text."""
    found = []
    for label in labels:
        value = line_of(text, label)
        word = re.split(r"[,;(]|\s[-–—]\s", value or "")[0].strip("[] ").lower()  # a remark may follow the word
        if value is None:
            found.append((label, "the line is missing"))
        elif label == "Production repo" and (not value or value.startswith('[the "production key"')):
            found.append((label, "write the production key `loop_paths.py show` prints"))
        elif label == "Merge policy" and word not in ("pr-only", "auto"):
            found.append((label, "write pr-only (or auto)"))
        elif label == "Commit subjects" and word not in ("conventional", "own"):
            found.append((label, "write conventional (or own)"))
        elif label == "Models" and unnamed_groups(value):
            found.append((label, "name all four groups: " + ", ".join(GROUPS)))
        elif label == "Budget per run":
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.suppress(SystemExit):
                collect_run_summary_budget.limits(None, path)
            if err.getvalue().strip():
                found.append((label, err.getvalue().strip().splitlines()[-1].split(path + ": ", 1)[-1]))
    return found


def check(args):
    """Print pass, or each line a run needs that the settings file lacks; return the exit code."""
    try:
        path = args.file or loop_paths.resolve(args.repo, args.specs)["settings"]
    except loop_paths.NotSet as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    text = read(path)
    if not text:
        print(f"error: the settings file {path} is missing or empty: run the setup skill", file=sys.stderr)
        return 2
    wrong = problems(text, path, QUICK if args.quick else REQUIRED)
    if not wrong:
        print(f"settings: pass ({path} has every line a run needs)")
        left = undetected(text)
        if left:
            print(f"note: {left} command line{'s' if left != 1 else ''} still {TO_DETECT}: the session "
                  "fills them in, so a run cannot use them yet")
        return 0
    print(f"settings: refused ({path})")
    for label, why in wrong:
        print(f"  {label}: {why}. The template's line: {template_line(label)}")
    print("a person adds or corrects these lines (a run does not change its own settings file); setup writes a "
          "complete file from the template")
    return 1


def template(_args):
    """Print the settings template."""
    text = read(TEMPLATE)
    if not text:
        print(f"error: the template {TEMPLATE} cannot be read", file=sys.stderr)
        return 2
    print(text, end="")
    return 0


def main(argv=None):
    """Run the chosen command."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser("check", help="check the settings file for every line a run needs")
    chk.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    chk.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    chk.add_argument("--file", help="check this settings file instead of the project's")
    chk.add_argument("--quick", action="store_true", help="check only the lines a quick run reads")
    chk.set_defaults(run=check)
    tpl = commands.add_parser("template", help="print the settings template")
    tpl.set_defaults(run=template)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
