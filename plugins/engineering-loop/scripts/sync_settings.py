"""Copy a split's rules.md Sensitive paths into the project's settings file, so the preflight's check 12 passes.

`sync_settings.py SPLIT` is intake's step after it writes rules.md: the settings file's `Sensitive paths:` line becomes
the list rules.md holds (`none` for none). It never drops a path the settings file already lists that rules.md does
not: it names them and stops, because a person set them; add them to rules.md (they stay protected) and run it again.
Exit 0: the line matches; 1: it stopped; 2: a file could not be read.
"""
import argparse
import gate_has_project
import os
import re
import sys

import interpreter
from check_backlog_scope import settings_text
from loop_md import console_replace, read_text, write_atomic
from select_checks_areas import sensitive_paths

on_preflight = gate_has_project.Part("preflight_files")
on_budget = gate_has_project.Part("check_backlog_budget")
__getattr__ = gate_has_project.reexports(__name__)

SETTINGS = "engineering-loop.md"
LABEL = "Sensitive paths"


def rules_paths(folder):
    """Return the Sensitive paths written in the split's rules.md, in order."""
    return on_preflight.rules_sensitive_list(read_text(os.path.join(folder, "rules.md")))


def command(folder):
    """Return the command line that does this for a split folder."""
    return interpreter.script_command(os.path.abspath(__file__), interpreter.path_word(folder))


def main(argv=None):
    """Write the line; print what was written."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", help="the split folder (its rules.md is read; the project's settings file is set)")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.split):
        print(f"sync_settings: no folder {os.path.abspath(args.split)}; name the split folder in full, "
              "[specs repo]/[project]/[split] (a path is read from here)", file=sys.stderr)
        return 2
    settings = os.path.join(os.path.dirname(os.path.abspath(args.split)), SETTINGS)
    if not os.path.isfile(settings):
        print(f"sync_settings: no settings file at {settings}; run setup first", file=sys.stderr)
        return 2
    try:
        want = rules_paths(args.split)
        have = sensitive_paths(None, settings)
    except (OSError, SystemExit, ValueError) as error:
        print(f"sync_settings: cannot read rules.md or the settings file ({error})", file=sys.stderr)
        return 2
    value = ", ".join(want) if want else "none"
    if on_budget.UNSAFE.search(value) or re.search(r"[\r\n]", value):
        print("sync_settings: a sensitive path holds a control character; fix rules.md", file=sys.stderr)
        return 1
    extra = [path for path in have if path not in want]
    if extra:
        print(f"sync_settings: the settings file lists {', '.join(extra)}, which rules.md does not; add them to "
              "rules.md's Sensitive paths (they stay protected) and run this again. Nothing was changed.")
        return 1
    write_atomic(settings, settings_text(settings, [(LABEL, value)]))
    print(f"sync_settings: {LABEL}: {value} (in {settings}, nothing committed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
