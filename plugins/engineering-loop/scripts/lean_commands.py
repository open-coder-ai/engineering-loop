"""The settings file's command lines run with nobody asked and its other lines steer a run, so a person sees the first,
and sees every change of any line.

`accept-commands --hash H --name RUN` is a person's step (person_step): it takes the file as it is now."""
import argparse
import difflib
import hashlib
import os
import sys

import check_backlog_scope
import interpreter
import lean_kept
import lean_open
import loop_paths
import person_step
from loop_md import clean_text, console_replace, read_text, stop
from onboard_rules import settings_commands

LABELS = ("Install", "Build", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
          "Rule tests")
KEY = "lean_commands"  # the record's key, one entry a repository
TEXT = "lean_settings"  # its key for the whole file as last seen, one entry a file
TITLE = "Commands the loop runs without asking:"


def now(settings, text=None):
    """Return {label: its commands} of the settings file as it is, or of the `text` it had when it was read."""
    found = {label: settings_commands(settings, (label,), text) for label in LABELS}
    return {label: commands for label, commands in found.items() if commands}


def lines(text):
    """Return a settings text's lines without what no reader sees: white space at an end, empty lines."""
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def digest(text):
    """Return the hash that names exactly these lines."""
    return hashlib.sha256("\n".join(lines(text)).encode("utf-8")).hexdigest()[:16]


def listing(commands):
    """Return commands as a person reads them, a line a label."""
    return "\n".join(f"  - {label}: {', '.join(f'`{clean_text(one)}`' for one in commands[label])}"
                     for label in LABELS if label in commands) or "  - none"


def remembered(repo):
    """Return the lines last seen for this repository, or None when none were."""
    return lean_kept.held(KEY, loop_paths.project_key(repo))


def remember(repo, settings, text):
    """Keep the settings as seen: the commands for this repository, the text for this very file. `text`: what was
    compared and shown; the file is not read again, for it may have changed since."""
    commands, place = now(settings, text), os.path.realpath(settings)
    if remembered(repo) != commands:
        lean_kept.keep(KEY, loop_paths.project_key(repo), commands)
    if lean_kept.held(TEXT, place) != text:
        lean_kept.keep(TEXT, place, text)


def differing(was, text):
    """Return (the lines only the old text has, those only the new one has)."""
    old, new = lines(was), lines(text)
    rows = [row for row in difflib.ndiff(old, new) if row[:2] in ("- ", "+ ")]
    return tuple("\n".join("  " + clean_text(row[2:]) for row in rows if row[0] == sign) or "  (none)"
                 for sign in "-+")


def compare(repo, settings, name, text, kept=None):
    """Return (what to print above the step, the stopping step or None) for the file's `text`. The same lines as before
    say nothing. `kept`: the text the open run keeps, for a file that was never seen by itself."""
    current, was = now(settings, text), remembered(repo)
    seen = lean_kept.held(TEXT, os.path.realpath(settings)) or kept
    if seen is None and was is None:
        return f"{TITLE}\n{listing(current)}", None
    if seen is None and was == current or seen is not None and lines(seen) == lines(text):
        return "", None
    before, after = (listing(was), listing(current)) if seen is None else differing(seen, text)
    script = lean_open.shown(lean_open.SCRIPTS, "lean_commands.py")
    allow = interpreter.script_command(script, "accept-commands", "--hash", digest(text), "--name", name)
    return "", (f"The settings file changed since it was last seen, so nothing was run.\nBefore:\n{before}\nNow:\n"
                f"{after}\nDO: show the person both. To take the new lines run NEXT on its own (their Allow is the "
                f"approval); else put the old ones back in {lean_open.shown(settings)}.\nNEXT: {allow}")


def accept(args, argv):
    """A person's step: take the settings file as it is; return the exit code."""
    repo = lean_open.top(args.repo)
    settings = loop_paths.locate(repo)["settings"]
    text = read_text(settings)
    if digest(text) != args.hash:
        print(f"accept-commands: REFUSED, nothing recorded: the lines changed again.\n"
              f"NEXT: {lean_open.q('next', args.name)}")
        return 1
    signal = check_backlog_scope.agent_signal()
    if signal:
        why = person_step.use_grant("lean_commands.py", argv)
        if why:
            print(f"REFUSED: {person_step.refusal('accept-commands', signal, why)}. The settings are yours to accept.")
            return 1
    remember(repo, settings, text)
    print(f"accept-commands: recorded.\nNEXT: {lean_open.q('next', args.name)}")
    return 0


def main(argv=None):
    """Run accept-commands; exit 0 when recorded, 1 when refused, 2 when it could not check."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    step = commands.add_parser("accept-commands", help="a person's step: take the settings file as it is")
    step.add_argument("--hash", required=True)
    step.add_argument("--name", required=True, help="the run that asked")
    step.add_argument("--repo", default=".")
    args = parser.parse_args(argv)
    try:
        return accept(args, argv)
    except (loop_paths.NotSet, OSError) as error:
        stop(f"could not check: {error}")


if __name__ == "__main__":
    sys.exit(main())
