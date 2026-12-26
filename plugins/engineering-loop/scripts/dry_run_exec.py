"""dry_run.py exec and drive: run one of the plugin's scripts, or the project driver, with the sandbox's own loop home.

A dry run is the loop's own sandbox, and a session in it needs no person's grant to work there. The gate refuses a
command that sets ENGINEERING_LOOP_HOME to another folder than the session's own (a person's grants live in it), and
never will for a dry run's sandbox either, so the command line carries no variable: dry_run.py sets it for the child
it starts, as it does for report and lead. The sandbox it names is never an argument's folder alone: it must be one
this machine's dry_run.py started, with a record in the person's own loop home, which a session cannot write.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys

import gate_unread
import loop_paths
import model_choice
import person_step
import verify_checkout
from dry_run_agent import MARKER
from dry_run_home import HOME_FOLDER, Stop, inside_a_sandbox, inside_home, person_home, person_record, sandbox_home

HERE = os.path.dirname(os.path.abspath(__file__))
OWN = "dry_run"  # the dry run's own scripts (this one, dry_run.py, dry_run_agent.py ...) are not run through exec
# Scripts exec runs with the person's own loop home, as a hand-driven session's gate hook and direct calls run: the
# verify checkouts are recorded and looked up there, and the gate's check reads the begun close reviews there.
PERSON_RECORDS = ("verify_checkout.py", "run_in_checkout.py", "loop_gate.py")


def proven(sandbox):
    """Stop unless the sandbox is one this machine's dry_run.py started: the marker's token matches the record in the
    person's own loop home, which a session cannot write, and the sandbox's loop home is a real folder inside it."""
    if gate_unread.item_session():  # a session in the sandbox already has the sandbox's own loop home
        raise Stop("exec and drive are refused in a loop item session: it already runs in its own loop home")
    if inside_a_sandbox(person_home()):  # a session can write a loop home in a sandbox, and forge a record there
        raise Stop(f"the loop home {person_home()} is in a dry-run sandbox, so its record proves nothing: left alone")
    try:
        with open(os.path.join(sandbox, MARKER), encoding="utf-8") as handle:
            token = json.load(handle).get("token")
    except (OSError, ValueError, AttributeError):
        token = None
    entry = person_record().get(sandbox)
    if not isinstance(entry, dict) or not isinstance(token, str) or not token or entry.get("token") != token \
            or entry.get("parent") != os.path.dirname(sandbox):
        raise Stop(f"{sandbox} is not a sandbox this machine's dry_run.py started (no matching record in the loop "
                   "home): its loop home is not used")
    home = sandbox_home(sandbox)
    if os.path.islink(home) or not os.path.isdir(home) or os.path.realpath(home) != os.path.join(sandbox, HOME_FOLDER):
        raise Stop(f"{home} is not the sandbox's own loop home (a folder in it, not a link): not used")


def sandbox_for(args, dry):
    """Return the sandbox to act on: --dir, else the one the current folder is in, else the last one started."""
    if args.dir:
        return dry.sandbox_of(args.dir)
    folder = os.path.realpath(os.getcwd())
    while not os.path.exists(os.path.join(folder, MARKER)):
        if os.path.dirname(folder) == folder:
            return dry.sandbox_of(None)
        folder = os.path.dirname(folder)
    return dry.sandbox_of(folder)


def child_env(sandbox, home=None):
    """Return the environment of a script run for the sandbox: its own loop home (or the home given), and no specs repo
    of the person's."""
    env = {**os.environ, loop_paths.ENV_HOME: home or sandbox_home(sandbox)}
    env.pop(loop_paths.ENV_SPECS, None)  # the sandbox's own record names its specs repo
    for name in [name for name in env if name.startswith("GIT_")]:  # git's own variables name other repos and files
        del env[name]
    return env


def script_path(name):
    """Return the path of a plugin script by its file name, or stop: a name only, a .py file, not a dry run's own."""
    if os.path.basename(name) != name or not name.endswith(".py") or name.startswith(OWN) \
            or not os.path.isfile(os.path.join(HERE, name)):
        raise Stop(f"{name} is not a script of the plugin that exec runs (a file name of its scripts folder, "
                   "not a dry_run script)")
    return os.path.join(HERE, name)


COMMAND_OPTIONS = ("--agent-command", "--preflight", "--gate-check", "--backlog-check")  # a command the step would run


def inside(path, sandbox):
    """Say whether a path, with links resolved, is the sandbox or in it."""
    real = os.path.realpath(path)
    return real == sandbox or real.startswith(sandbox + os.sep)


def share_checkouts(sandbox):
    """Copy the sandbox's verify checkouts from the person's record into the sandbox's own, for the scripts that run
    with the sandbox's loop home (their git in the specs repo must know the checkout there). Only from the person's
    home into the sandbox's, never back: a session can write the sandbox's records."""
    under = sandbox + os.sep
    checkouts = {path: entry for path, entry in verify_checkout.read_record().items() if path.startswith(under)}
    if not checkouts:
        return
    try:
        with inside_home(sandbox), loop_paths.exclusive(loop_paths.home(), "the checkout registry"):
            verify_checkout.write_record({**verify_checkout.read_record(), **checkouts})
    except OSError as error:
        raise Stop(f"the checkouts of {sandbox} cannot be recorded in its loop home: {error}") from error


def share_if_proven(sandbox):
    """share_checkouts for report and clean, whose checks run git in the specs repo with the sandbox's loop home: only
    for a sandbox proven() accepts; any other is left as it is."""
    try:
        proven(sandbox)
    except Stop:
        return
    share_checkouts(sandbox)


def forget_checkouts(sandbox):
    """Take the checkouts of a removed sandbox off the person's record (exec's verify_checkout.py puts them there)."""
    under = sandbox + os.sep
    if not any(path.startswith(under) for path in verify_checkout.read_record()):
        return
    with loop_paths.exclusive(loop_paths.home(), "the checkout registry"):
        kept = {path: entry for path, entry in verify_checkout.read_record().items() if not path.startswith(under)}
        verify_checkout.write_record(kept)


def refuse_unsafe(script, words, sandbox):
    """Stop unless exec may run this script and these words: a person's step is never run here (its grant is read
    from the sandbox's loop home, which a session can write), the folder it runs in and every path it is given are in
    the sandbox, the sandbox's specs repo is one of its own, and no word hands the step a command to run."""
    named = [word for word in words if word in person_step.STEPS.get(script, ())
             and (word != "git-hooks" or "remove" in words)]
    if named:
        raise Stop(f"{script} {named[0]} is a person's step: exec never runs it (a person runs it at the app's "
                   "permission prompt)")
    if script == "loop_gate.py" and next((word for word in words if not word.startswith("-")), "") == "hook":
        raise Stop("loop_gate.py hook is run by the app only: a hook input piped into it would count a call that was "
                   "never made (loop_gate.py check is the way to judge a command)")
    if not inside(os.getcwd(), sandbox):
        raise Stop(f"exec runs only in the sandbox: the current folder {os.getcwd()} is not in {sandbox}")
    for word in words:
        head = word.partition("=")[0]
        if head in COMMAND_OPTIONS:
            raise Stop(f"{head} hands a step a command to run: exec does not take it (drive runs the driver)")
        for part in re.split("=", word):
            where = os.path.join(os.getcwd(), os.path.expanduser(part))
            if part and (os.sep in part or part[0] in "~." or os.path.exists(where)) and not inside(where, sandbox):
                raise Stop(f"{part} is outside the sandbox {sandbox}: exec acts only on the sandbox's own files")
    try:
        specs = loop_paths.resolve(os.path.join(sandbox, "production")).get("specs")
    except loop_paths.NotSet:
        specs = None
    if specs and not inside(specs, sandbox):
        raise Stop(f"the sandbox's specs repo is {specs}, outside it: its record was changed; exec is refused")


def run_script(args, dry):
    """exec: run one plugin script in the current folder with the sandbox's loop home (PERSON_RECORDS: with the
    person's); return its exit status."""
    path = script_path(args.script)
    sandbox = sandbox_for(args, dry)
    proven(sandbox)
    with dry.inside_home(sandbox):  # the specs repo the sandbox's own record names
        refuse_unsafe(args.script, args.words, sandbox)
    home = person_home() if args.script in PERSON_RECORDS else None
    if home is None:
        share_checkouts(sandbox)
    env = child_env(sandbox, home)
    return subprocess.run([sys.executable, path, *args.words], env=env, check=False).returncode


def drive_command(sandbox, split, models=None):
    """Return the project driver's command line for a driver-led sandbox: its sandbox preflight, no real one, and the
    person's model answers (the driver takes no default for a group)."""
    stand_in = f"{shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, 'dry_run.py'))} preflight __FOLDER__"
    return [sys.executable, os.path.join(HERE, "project_run.py"), "start", "--repo",
            os.path.join(sandbox, "production"), "--preflight", stand_in, *(["--split", split] if split else []),
            *[word for group, model in (models or {}).items() for word in (f"--model-{group}", model)]]


def split_to_drive(sandbox, asked):
    """Return the split to drive on layout 2 (the one project split, or the asked one), None on layout 1."""
    paths = loop_paths.resolve(os.path.join(sandbox, "production"))
    if paths.get("layout") != 2:
        return None
    splits = sorted(name for name, one in loop_paths.split_dirs(paths).items()
                    if loop_paths.split_kind(one) == "project")
    if asked in splits or (asked is None and len(splits) == 1):
        return asked or splits[0]
    raise Stop(f"name the split to drive with --split: one of {', '.join(splits) or 'none (no project split)'}")


def drive(args, dry):
    """drive: run the project driver of a driver-led project sandbox with its sandbox preflight; return its exit."""
    sandbox = sandbox_for(args, dry)
    proven(sandbox)
    if dry.marked_case(sandbox).get("kind") != "project":
        raise Stop(f"{sandbox} is not a project dry run; drive runs the driver of a project case")
    if dry.led_by(sandbox) == "agent":
        raise Stop(f"{sandbox} is an agent-led project dry run; run it with: dry_run.py lead")
    with dry.inside_home(sandbox):
        argv = drive_command(sandbox, split_to_drive(sandbox, args.split), model_choice.from_args(args))
    if args.dry:
        print(f"driver command: {shlex.join(argv)}")
        print(f"loop home: {sandbox_home(sandbox)}")
        return 0
    return subprocess.run(argv, cwd=os.path.join(sandbox, "production"), env=child_env(sandbox), check=False).returncode


def add_parsers(commands, dry):
    """Add the exec and drive commands to dry_run.py's parser; dry is the dry_run module."""
    exe = commands.add_parser("exec", help="run one of the plugin's scripts with the sandbox's own loop home",
                              allow_abbrev=False)
    exe.add_argument("--dir", help="the sandbox (default: the one the current folder is in, else the last started)")
    exe.add_argument("script", help="a script's file name in the plugin's scripts folder, such as loop_paths.py")
    exe.add_argument("words", nargs=argparse.REMAINDER, help="what the script is given")
    exe.set_defaults(run=lambda args: run_script(args, dry))
    dri = commands.add_parser("drive", help="run the project driver of a driver-led project dry run",
                              allow_abbrev=False)
    dri.add_argument("--dir", help="the sandbox (default: the one the current folder is in, else the last started)")
    dri.add_argument("--split", help="layout 2: the split to drive (default: the one project split)")
    dri.add_argument("--dry", action="store_true", help="print the driver's command line and start nothing")
    model_choice.add_flags(dri)  # the person's answers, as for start
    dri.set_defaults(run=lambda args: drive(args, dry))
