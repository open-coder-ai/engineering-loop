"""Refuse a commit, pull request or merge on a loop/ branch of a production repo that breaks one of the loop's rules."""
import argparse
import datetime
import fnmatch
import functools
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

import check_backlog
import check_tests_locked
import gate_plain_folder as folder_context
import gate_address
import gate_agents
import gate_commands
import gate_confread
import gate_config
import gate_folders
import gate_gitargs
import gate_has_project
import gate_hook_write
import gate_hooks_remove
import gate_layout2
import gate_lines
import gate_options
import gate_readings
import gate_records
import gate_seen
import gate_session
import gate_step_env
import gate_named_branch
import gate_push
import gate_trust
import gate_unread
import gate_wrappers
import loop_paths
import person_step
import verify_record
import interpreter
from loop_md import console_replace, stdin_text
from loop_gate_names import *  # noqa: F401,F403
from loop_gate_judge import (  # noqa: F401
    Judge, JudgeCore, JudgeGit, JudgeSpecs, JudgeGh, JudgeL2, held_state_files, state_parent,
)
from loop_gate_hookio import (  # noqa: F401
    FILE_TOOLS, POWERSHELL_REFUSAL, ACCEPT_CONFIG, path_key, path_values, file_judged, person_steps, person_step_answer,
)
from loop_gate_push import pushed_branches, check_push  # noqa: F401
from loop_gate_hook import judge, judged, hook, hook_judged, hook_event_judged, refuse  # noqa: F401


def hook_text(name):
    """Return the exact text git-hooks install writes for a hook: the same script, pointing at this plugin's gate."""
    text = HOOK_SCRIPT.replace("__MARK__", HOOK_MARK).replace("__VERSION__", str(HOOK_VERSION))
    text = text.replace("__GATE__", shlex.quote(os.path.abspath(__file__)))
    return text.replace("__ARGS__", HOOK_CHECKS[name])


def hooks_installed(repo):
    """Say whether each of the loop's git hooks in this clone is byte for byte what git-hooks install writes here."""
    try:
        folder = hooks_folder(repo)
    except CannotCheck:
        return False
    for name in HOOK_CHECKS:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8", newline="") as handle:
                if handle.read() != hook_text(name):
                    return False
        except (OSError, ValueError):
            return False
        if not os.access(path, os.X_OK):
            return False
    return True


def git_hooks(args, argv=()):
    """Install the optional git hooks in this clone, say which are there, or remove the loop's own; removing is a
    person's step."""
    if args.action == "remove":
        return gate_hooks_remove.command(args.repo, list(argv))
    if folder_context.hooks_absent(loop_paths, args.repo):  # a recorded plain folder: no git, so no hooks, exit 0
        return 0
    try:
        folder = hooks_folder(args.repo)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    states = {name: gate_hook_write.own_hook_state(os.path.join(folder, name)) for name in HOOK_CHECKS}
    gate = os.path.abspath(__file__)
    if args.action == "status":
        for name, state in states.items():
            shown = {"ours": "installed", "absent": "not installed", "foreign": "foreign hook present",
                     "broken": "broken (empty or not executable): install again"}[state]
            stale = "; but loop_gate.py is not at its path any more: install again" if (
                state == "ours" and f"GATE={shlex.quote(gate)}\n" not in (read(os.path.join(folder, name)) or "")
            ) else ""
            text = gate_hook_write.raw_text(os.path.join(folder, name)) if state == "ours" else None
            if state == "ours" and not stale and text != hook_text(name):  # the version line alone is not trusted
                old = hook_version(text)
                stale = (f"; stale: version {old or 'none'}"
                         f"{', the version line is current but the text is not' if old == str(HOOK_VERSION) else ''}, "
                         f"this plugin writes {HOOK_VERSION}: run "
                         + interpreter.script_command(gate, "git-hooks install --repo",
                                                      interpreter.path_word(os.path.abspath(args.repo))))
            print(f"{name}: {shown}{stale}")
        print(HOOKS_LIMIT)
        return 0
    foreign = [name for name, state in states.items() if state == "foreign"]
    if foreign:
        for name in foreign:
            print(f"refused: {os.path.join(folder, name)} is a hook this script did not write; nothing was installed. "
                  f"Chain it yourself: add `{interpreter.script_command(gate, HOOK_CHECKS[name])}` to it.",
                  file=sys.stderr)
        return 1
    try:
        os.makedirs(folder, exist_ok=True)
        for name in HOOK_CHECKS:
            gate_hook_write.write_hook(folder, name, hook_text(name))
            print(f"installed {os.path.join(folder, name)}")
    except OSError as error:
        print(f"error: a hook could not be written ({error}); a hook is either whole or as it was.", file=sys.stderr)
        return 1
    print(HOOKS_LIMIT)
    return 0


def main(argv=None):
    """Run as a hook, or check one event; exit 0 when allowed, 1 when refused, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    pre = commands.add_parser("hook", help="read a pre-tool hook event from stdin and refuse a command that breaks it")
    pre.add_argument("--agent", choices=gate_agents.AGENTS, default=None,
                     help="the agent that sends the event, when it is not Claude Code (hooks/AGENTS-HOOKS.md)")
    chk = commands.add_parser("check", help="check the repo before a commit, a pull request or a merge")
    chk.add_argument("event", choices=("commit", "pr", "merge", "push", "snapshot"))
    chk.add_argument("--repo", default=".", help="the repository (default: current directory)")
    chk.add_argument("--base", help="with pr or merge in project mode: the branch the pull request goes into")
    chk.add_argument("--branch", help="judge this loop/[name] branch as origin has it, after a fetch, not the branch "
                     "checked out (check pr and check merge only)")
    chk.add_argument("--tests", action="store_true",
                     help="with commit and no tests lock: this is a '[nnn] T[nn] tests: ...' commit")
    chk.add_argument("--message-file", help="with commit: the file holding the commit message (a commit-msg hook)")
    chk.add_argument("--before-message", action="store_true",
                     help="with commit: the message is not known yet (a pre-commit hook)")
    chk.add_argument("--folder", help="with snapshot: the folder chosen with loop_paths.py set --folder")
    chk.add_argument("--anchor", help="with snapshot: the hash `folder_backend.py head` printed, kept elsewhere")
    chk.add_argument("--git-hook", action="store_true",
                     help="run from a git hook: say nothing where the loop does not know this repo; a push reads stdin")
    acc = commands.add_parser("accept-config", help="a person's step: record the repo's protected git settings")
    acc.add_argument("--repo", default=".", help="the repository (default: current directory)")
    hooks = commands.add_parser("git-hooks", help="install, show or remove the optional git hooks of the checks",
                                allow_abbrev=False)  # the permission prompt reads the words as written
    hooks.add_argument("action", choices=("install", "status", "remove"))
    hooks.add_argument("--repo", default=".", help="the production clone (default: current directory)")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        gate_agents.STATE["agent"] = args.agent
        return hook()
    if args.mode == "git-hooks":
        return git_hooks(args, sys.argv[1:] if argv is None else argv)
    if args.mode == "accept-config":
        return gate_confread.accept(args.repo, list(sys.argv[1:] if argv is None else argv), known)
    if args.event == "snapshot":
        return gate_has_project.load("gate_snapshot").run(args)
    if args.git_hook and not known(args.repo):
        return 0
    if (absent := folder_context.check_absent(loop_paths, args.repo, args.event)) is not None:  # folder: no git
        return absent
    try:
        why = stuck_repo(args.repo) if not args.git_hook and args.event in ("commit", "push") else ""
    except Exception:  # noqa: BLE001 - the look is extra: the check below still reports what it finds
        why = ""
    if why:
        one_line = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", lambda hit: "\\x%02x" % ord(hit.group()), why)
        print(f"error: cannot check: {one_line}", file=sys.stderr)
        return 2
    try:
        if args.branch and args.event not in ("pr", "merge"):
            raise CannotCheck("--branch goes with check pr or check merge")
        named = {}
        if args.branch:
            head, gone = gate_named_branch.resolve(args.repo, args.branch, args.base)
            named = {"branch": args.branch, "head": head}
        if args.branch and gone:
            findings = gone
        elif args.git_hook and args.event == "push":
            findings = check_push(args.repo, stdin_text())
        else:
            message = commit_message(args.message_file) if args.message_file else ""
            findings = check(args.repo, args.event, message or "", tests_commit=args.tests, asked=True,
                             message_known=not args.before_message, target=args.base, staged=args.git_hook,
                             **named)
            if args.event == "commit":
                findings += rule_commit_attribution(message)
    except Exception as error:  # an unexpected failure is "could not check" (2), never "refused" (1)
        unexpected = f"the check failed before it reached a verdict ({type(error).__name__}: {error})"
        told = isinstance(error, (CannotCheck, gate_has_project.AddOnMissing))
        print(f"error: {error if told else unexpected}", file=sys.stderr)
        return 2
    if findings:
        print(f"loop rules: REFUSED before {args.event}")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"loop rules: pass before {args.event}")
    return 0


if __name__ == "__main__":
    loop_paths.SANDBOX_LINKS = True  # a session driven by hand reads the person's loop home (dry_run_links)
    sys.exit(main())
