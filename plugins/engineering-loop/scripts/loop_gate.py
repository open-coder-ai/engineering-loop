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
import folder_context
import gate_address
import gate_commands
import gate_confread
import gate_config
import gate_folders
import gate_gitargs
import gate_hook_write
import gate_layout2
import gate_snapshot
import gate_lines
import gate_options
import gate_project_names
import gate_project_wire
import gate_readings
import gate_records
import gate_seen
import gate_session
import gate_step_env
import gate_push
import gate_trust
import gate_unread
import gate_wrappers
import loop_paths
import person_step
import project_unpark
import project_verify
import verify_record
from loop_md import console_replace, stdin_text
from loop_gate_names import *  # noqa: F401,F403
from loop_gate_judge import (  # noqa: F401
    Judge, JudgeCore, JudgeGit, JudgeSpecs, JudgeGh, JudgeL2, held_state_files, state_parent,
)
from loop_gate_hookio import (  # noqa: F401
    FILE_TOOLS, POWERSHELL_REFUSAL, ACCEPT_CONFIG, path_key, path_values, file_judged, person_steps, person_step_answer,
)
from loop_gate_push import pushed_branches, check_push  # noqa: F401



def judge(command, cwd):
    """Return the loop's findings for a shell command: refusals for what breaks a rule or cannot be read.

    A command with a backslash-newline is read twice, joined and with the line broken after a comment, and refused if
    either reading is: the joiner does not know every place the shell ends a comment. On Windows every reading is
    made again as Git Bash runs the command (a backslash escapes, ~ is $HOME), and a refusal in either stands.
    """
    found = Judge().run(command, cwd)
    if any(mark in command for mark in ("$(", "`", "<(", ">(")) and (judges(cwd) or watching_command(command, cwd)):
        unread, written, inners = gate_unread.judged(command, cwd)  # a value is judged as if written literally
        found = gate_unread.refusals(unread) + found
        found += Judge().run(written, cwd) if written != command and not unread else []
        for inner in inners:  # what a reader runs is judged as if typed on its own
            found += Judge().run(inner, cwd)
    broken = gate_lines.joined(command, broken=True)
    if "\\\n" in command and broken != gate_lines.joined(command):
        found += Judge().run(broken, cwd)
    if WINDOWS and not gate_readings.READING["git_bash"]:  # Git Bash drops a backslash the first reading keeps
        with gate_readings.as_git_bash():
            found += judge(command, cwd)
    return list(dict.fromkeys(found))


def judged(command, repo):
    """Return the hook's findings for a command: dry-run refusals first, then the loop's own."""
    findings = list(dict.fromkeys(judge(command, repo)))
    if CLOCK["expired"]:
        raise OutOfTime("the hook's time is used up")
    dry = [item for item in findings if isinstance(item, DryRun)]
    rest = [item for item in findings if not isinstance(item, DryRun)]
    head = "Engineering loop: refused. This is a dry run; nothing leaves this machine.\n" if dry else (
        "Engineering loop: refused.\n" if rest else "")
    return head + "\n".join(f"- {item}" for item in [*dry, *rest]) if findings else ""


def hook():
    """Judge a pre-tool hook event read from stdin (hook_judged)."""
    return hook_judged()


def hook_judged():
    """Judge a pre-tool hook event read from stdin, with git's answers kept for this one call only: the caches are
    set and cleared here, so none outlives the call, however it ends."""
    gate_trust.CACHE, loop_paths.GIT_CACHE = {}, {}
    try:
        return hook_event_judged()
    finally:
        gate_trust.CACHE = loop_paths.GIT_CACHE = None


def hook_event_judged():
    """Judge the shell command in a pre-tool hook event read from stdin; say nothing unless it is refused.

    Input the gate cannot read (empty, malformed, no command for a Bash or PowerShell call) is refused, not allowed.

    A failure while judging refuses the command where the loop judges commits or a dry run holds the folder. A
    PowerShell tool call is refused there, unread, because the gate reads only POSIX shell; elsewhere it passes.
    """
    try:
        payload = json.loads(stdin_text())
        tool = payload.get("tool_name")
        repo = payload.get("cwd") or "."
        command = payload["tool_input"]["command"] if tool in (None, "Bash", "PowerShell") else ""
        if tool in FILE_TOOLS and not isinstance(payload["tool_input"], dict):
            raise TypeError("the tool input is not an object")
        targets = path_values(payload["tool_input"]) if tool in FILE_TOOLS else []
        if not isinstance(command, str) or not isinstance(repo, str) \
                or not all(isinstance(item, str) and "\0" not in item for item in targets):
            raise TypeError("the command or folder is not text")
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        deny(UNREADABLE_INPUT)
        return 0
    reason = ""
    try:
        with within(HOOK_BUDGET):
            mark_hook_seen(repo, payload.get("session_id"))
            moved = gate_trust.moved_top(repo, known)
            if moved:
                refuse(moved, repo, payload, ["moved-top"])
                return 0
            changed = [] if tool not in (None, "Bash") or ACCEPT_CONFIG.match(command) \
                else gate_confread.findings(repo, known)
            if changed:  # a protected git setting differs from what the gate first read (gate_confread)
                refuse("Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in changed), repo, payload,
                       ["config-changed"])
                return 0
            guarded = watching(repo)
            if tool == "PowerShell":
                if guarded:
                    refuse(POWERSHELL_REFUSAL, repo, payload, ["powershell"])
                return 0
            try:
                reason = "\n".join(dict.fromkeys(file_judged(tool, item, repo) for item in targets)).strip() \
                    if tool in FILE_TOOLS else judged(command, repo)
            except Exception as error:  # noqa: BLE001 - whatever went wrong, the hook still answers
                if tool not in FILE_TOOLS and not (guarded or isinstance(error, (RecursionError, MemoryError))
                                                   or watching_command(command, repo)):
                    return 0
                reason = ("Engineering loop: refused. The gate could not finish checking this command "
                          f"({type(error).__name__}: {error}). Where the loop judges commits, what it cannot check "
                          "it refuses; run it again, or ask a person.")
            if not reason and tool in (None, "Bash"):
                reason = person_step_answer(payload, command, repo)
            if not reason and CLOCK["expired"]:  # a question that ran out of time is no answer to allow on
                reason = ("Engineering loop: refused. The gate ran out of time while it checked this command. Where "
                          "the loop judges commits, what it cannot check it refuses; run it again, or ask a person.")
    except Exception as error:  # noqa: BLE001 - the clock or the first look failed
        reason = f"Engineering loop: refused. The gate failed before it could look ({type(error).__name__}: {error})."
    if reason:
        refuse(reason, repo, payload, gate_seen.rule_ids(reason) or ["gate-refusal"])
    return 0


def refuse(reason, repo, payload, ids):
    """Print a refusal, then count it under its rule ids for the call's session (gate_hooks.mark_hook_seen): the ids
    only, never the command, so the record says which rule refused and how often, not what was run."""
    deny(reason)
    try:
        mark_hook_seen(repo, payload.get("session_id"), denied=ids)
    except Exception:  # noqa: BLE001 - the count never changes the answer, which is already given
        pass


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


def git_hooks(args):
    """Install the optional git hooks in this clone, or say which are there; the person runs this, never an agent."""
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
                         f"this plugin writes {HOOK_VERSION}: run python3 {shlex.quote(gate)} git-hooks install --repo "
                         f"{shlex.quote(os.path.abspath(args.repo))}")
            print(f"{name}: {shown}{stale}")
        print(HOOKS_LIMIT)
        return 0
    foreign = [name for name, state in states.items() if state == "foreign"]
    if foreign:
        for name in foreign:
            print(f"refused: {os.path.join(folder, name)} is a hook this script did not write; nothing was installed. "
                  f"Chain it yourself: add 'python3 {gate} {HOOK_CHECKS[name]}' to it.", file=sys.stderr)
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
    commands.add_parser("hook", help="read a pre-tool hook event from stdin and refuse a command that breaks a rule")
    chk = commands.add_parser("check", help="check the repo before a commit, a pull request or a merge")
    chk.add_argument("event", choices=("commit", "pr", "merge", "push", "snapshot"))
    chk.add_argument("--repo", default=".", help="the repository (default: current directory)")
    chk.add_argument("--base", help="with pr or merge in project mode: the branch the pull request goes into")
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
    hooks = commands.add_parser("git-hooks", help="install or show the optional git hooks that run these checks")
    hooks.add_argument("action", choices=("install", "status"))
    hooks.add_argument("--repo", default=".", help="the production clone (default: current directory)")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        return hook()
    if args.mode == "git-hooks":
        return git_hooks(args)
    if args.mode == "accept-config":
        return gate_confread.accept(args.repo, list(sys.argv[1:] if argv is None else argv), known)
    if args.event == "snapshot":
        return gate_snapshot.run(args)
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
        if args.git_hook and args.event == "push":
            findings = check_push(args.repo, stdin_text())
        else:
            message = commit_message(args.message_file) if args.message_file else ""
            findings = check(args.repo, args.event, message or "", tests_commit=args.tests, asked=True,
                             message_known=not args.before_message, target=args.base)
            if args.event == "commit":
                findings += rule_commit_attribution(message)
    except Exception as error:  # an unexpected failure is "could not check" (2), never "refused" (1)
        unexpected = f"the check failed before it reached a verdict ({type(error).__name__}: {error})"
        print(f"error: {error if isinstance(error, CannotCheck) else unexpected}", file=sys.stderr)
        return 2
    if findings:
        print(f"loop rules: REFUSED before {args.event}")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"loop rules: pass before {args.event}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
