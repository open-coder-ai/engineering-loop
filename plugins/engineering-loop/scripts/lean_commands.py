"""The settings file's command lines run with nobody asked, so a person sees them, and sees every change of them.

`accept-commands --hash H --name RUN` is a person's step (person_step): it takes the lines as they are now."""
import argparse
import hashlib
import json
import sys

import check_backlog_scope
import interpreter
import lean_kept
import lean_open
import loop_paths
import person_step
from loop_md import clean_text, console_replace, stop
from onboard_rules import settings_commands

LABELS = ("Install", "Build", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
          "Rule tests")
KEY = "lean_commands"  # the record's key, one entry a repository
TITLE = "Commands the loop runs without asking:"


def now(settings):
    """Return {label: its commands} of the settings file as it is."""
    found = {label: settings_commands(settings, (label,)) for label in LABELS}
    return {label: commands for label, commands in found.items() if commands}


def digest(commands):
    """Return the hash that names exactly these lines."""
    return hashlib.sha256(json.dumps(commands, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def listing(commands):
    """Return commands as a person reads them, a line a label."""
    return "\n".join(f"  - {label}: {', '.join(f'`{clean_text(one)}`' for one in commands[label])}"
                     for label in LABELS if label in commands) or "  - none"


def remembered(repo):
    """Return the lines last seen for this repository, or None when none were."""
    return lean_kept.held(KEY, loop_paths.project_key(repo))


def remember(repo, commands):
    """Keep the lines as seen for this repository."""
    lean_kept.keep(KEY, loop_paths.project_key(repo), commands)


def compare(repo, settings, name):
    """Return (what to print above the step, the stopping step or None). The same lines as before say nothing."""
    current, was = now(settings), remembered(repo)
    if was == current:
        return "", None
    if was is None:
        return f"{TITLE}\n{listing(current)}", None
    script = lean_open.shown(lean_open.SCRIPTS, "lean_commands.py")
    allow = interpreter.script_command(script, "accept-commands", "--hash", digest(current), "--name", name)
    return "", (f"The settings' command lines changed since they were last seen, so nothing was run.\nBefore:\n"
                f"{listing(was)}\nNow:\n{listing(current)}\nDO: show the person both. To take the new lines run NEXT "
                f"on its own (their Allow is the approval); else put the old ones back in {lean_open.shown(settings)}."
                f"\nNEXT: {allow}")


def accept(args, argv):
    """A person's step: take the command lines as they are; return the exit code."""
    repo = lean_open.top(args.repo)
    current = now(loop_paths.locate(repo)["settings"])
    if digest(current) != args.hash:
        print(f"accept-commands: REFUSED, nothing recorded: the lines changed again.\n"
              f"NEXT: {lean_open.q('next', args.name)}")
        return 1
    signal = check_backlog_scope.agent_signal()
    if signal:
        why = person_step.use_grant("lean_commands.py", argv)
        if why:
            print(f"REFUSED: {person_step.refusal('accept-commands', signal, why)}. The commands are yours to accept.")
            return 1
    remember(repo, current)
    print(f"accept-commands: recorded.\nNEXT: {lean_open.q('next', args.name)}")
    return 0


def main(argv=None):
    """Run accept-commands; exit 0 when recorded, 1 when refused, 2 when it could not check."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    step = commands.add_parser("accept-commands", help="a person's step: take the settings' command lines as they are")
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
