"""Check that everything a project run needs is in place before it starts; print one pass, fail or skipped line."""
import argparse
import os
import shutil
import subprocess
import sys
import uuid

import folder_context
import gate_unread
import loop_paths
import preflight_accept
import preflight_remotes
import project_run
import suite_clone
from loop_md import console_replace
from preflight_agent import PROBE, REFUSED, MAX_TURNS, check_agent, probe_agent
from preflight_base import HERE, NO_LIMIT, CouldNot, raw, plain, unnamed, read, run, no_gh, no_origin, approve_hint
from preflight_commands import COMMANDS, LATER, check_commands
from preflight_context import build_context, split_folder
from preflight_files import (VERSION, NAME, WORDS, version_of, check_programs, secret_names, check_keys, allowed_names,
                             check_guardrails, rules_sensitive, check_sensitive, check_budget)
from preflight_launch import (NO_UID, DETECTION, LAUNCH_SECONDS, LAUNCH_DETECTION, LAUNCH_CODE, uid_line,
                              run_launch_child, launch_lines, separation_lines)
from preflight_probe import (PROBE_BRANCH, DUMMY_PUSH, NEEDED, run_is_live, probe_writable, probe_clone,
                             missing_commands, probe_limits)
from preflight_repo import (REPO_NAME, SAFE, check_approval, check_repo, remote_heads, check_specs,
                            check_default_branch, check_ci, check_hooks)
from preflight_rules import (GITHUB, PART, gh_json, required_by_branch, required_by_rules, github_base, requires_checks,
                             protection_flags, protection_checks, ruleset_types, rule_line, check_lines,
                             effective_rules)
from preflight_token import bypass_text, token_rights, report_rules

NOT_RUN = "approval invalid, not run"
GATED = (6, 7, 11)


CHECKS = (
    (1, "approval", check_approval), (2, "repo", check_repo), (3, "specs repo", check_specs),
    (4, "default branch", check_default_branch), (5, "CI", check_ci), (6, "commands", check_commands),
    (7, "programs", check_programs), (8, "keys", check_keys), (9, "guardrails", check_guardrails),
    (10, "git hooks", check_hooks), (11, "agent", check_agent), (12, "sensitive paths", check_sensitive),
    (13, "budget", check_budget),
)


REPO_CHECKS = (2, 3, 5, 6)
DRAFT_SKIPS = {1: "no approval is asked for before the person approves", 11: "the probe session starts with the "
               "project, not at intake", 13: "approve writes the settings lines this compares"}


def run_checks(ctx, out=sys.stdout):
    """Run every check (only the repository checks, before any approval, when ctx has repo_only), print one line
    each, and return the statuses in order."""
    found = []
    for number, name, function in CHECKS:
        if ctx.get("repo_only") and number not in REPO_CHECKS:
            continue
        if ctx.get("draft") and number in DRAFT_SKIPS:
            print(f"{'skipped':<7} {number:>2} {name}: {DRAFT_SKIPS[number]} (draft)", file=out)
            found.append("skipped")
            continue
        if not ctx.get("repo_only") and not ctx.get("draft") and number in GATED and found and found[0] != "pass":
            status, message = "fail", NOT_RUN
            print(f"{status:<7} {number:>2} {name}: {message}", file=out)
            found.append(status)
            continue
        try:
            status, message = folder_context.swap(ctx, number, function)(ctx)
        except (OSError, subprocess.SubprocessError) as error:
            status, message = "fail", f"could not run ({type(error).__name__}); a person must run this check by hand"
        status, message, hint = preflight_accept.apply(ctx, number, status, message)
        print(f"{status:<7} {number:>2} {name}: {message}", file=out)
        if hint:
            print(hint, file=out)
        found.append(status)
        extra = ctx.pop("after", None)
        if extra:
            print(f"{extra[0]:<7} {number:>2} {name}: {extra[1]}", file=out)
            found.append(extra[0])
    return found


def main(argv=None):
    """Run the checks; exit 0 when every one passes or skips, 1 when any fails, 2 when they could not run."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    words_help = ("[check | repo | draft | remotes] [project folder]; found from the repo if omitted. repo runs only "
                  "the repository checks (2, 3, 5, 6), which need no approval or backlog: intake runs it before it "
                  "writes the backlog. draft runs every check but the approval, the agent probe and the settings "
                  "lines (1, 11, 13) on a folder not yet approved. remotes prints one line and checks only that the "
                  "specs repo and the production repo each have a remote")
    parser.add_argument("words", nargs="*", help=words_help)
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--specs", help="use this specs repo instead of the saved one")
    parser.add_argument("--gh", default="gh", help="the gh command line")
    parser.add_argument("--agent", help="the agent tool whose headless command is probed (default: from preflight.md)")
    parser.add_argument("--agent-command", help="probe with this command line; __PROMPT__, __ALLOWED__ and __MODE__ "
                                                "stand in (strict needs __MODE__)")
    parser.add_argument("--timeout", type=int, default=project_run.COMMAND_SECONDS,
                        help="seconds a command or the probe session may take")
    args = parser.parse_args(argv)
    named = args.words[:1] in (["check"], ["repo"], ["draft"], ["remotes"])
    mode = args.words[0] if named else "check"
    words = args.words[1:] if named else args.words
    if len(words) > 1:
        parser.error("at most one project folder")
    if mode == "remotes":
        return preflight_remotes.remotes_mode(args.repo, args.specs)
    if mode != "check" and (gate_unread.item_session() or os.environ.get("ENGINEERING_LOOP_ALLOWED")):
        print(f"error: preflight.py {mode} runs the commands preflight.md names with no approval, so it runs only at "
              "intake, in the person's own session, never in an item session", file=sys.stderr)
        return 2
    try:
        ctx = build_context(args, words)
        ctx["repo_only"], ctx["draft"] = mode == "repo", mode == "draft"
        loop_paths.going_out({"production": ctx["root"], "folder_mode": ctx["folder_mode"]}, ctx["pre"])
        found = run_checks(ctx)
        for line in folder_context.report(ctx, report_rules, token_rights, separation_lines):
            print(line)
        # repo mode follows `remotes`, which intake runs first; check and draft say it again before their summary
        needs = None if mode == "repo" else preflight_remotes.for_context(ctx)
        if needs:
            print(needs)
    except CouldNot as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"preflight: {found.count('pass')} pass, {found.count('fail')} fail, {found.count('skipped')} skipped")
    return 1 if "fail" in found else 0


if __name__ == "__main__":
    sys.exit(main())
