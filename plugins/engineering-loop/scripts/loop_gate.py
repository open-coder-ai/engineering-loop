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
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse

import check_backlog
import check_tests_locked
import gate_address
import gate_commands
import gate_confread
import gate_config
import gate_folders
import gate_gitargs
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
from gate_base import (  # noqa: F401
    LOOP_FILE, RefMatcher, Named, BRANCH, LOOP_PREFIX, UNREAD_REF, BUILT, ENV_SET, COMMAND_ENV, UNPARSED,
    STDIN_PUSH, STDIN_CONFIG, STDIN_GIT, POSITIONAL, CARRIED, XARGS_SHELL, STEP_ENV, SCRIPT, LOOP_REF, EXPANSION,
    GITWORD, WRAPPED, BRACES, CURRENT, PUSH_LIKE, PR_LINK, HOOKS_REFUSAL, ZEROS, COMMIT_VALUES, SCRIPT_DEPTH,
    ALIAS_DEPTH, HOOK_VERSION, UNREADABLE, SHELLS, GIT_VALUE_FLAGS, WINDOWS, REDIRECTED, BARE_REFUSAL, UNREAD_WORD,
    EVAL_WORD, NETWORK_WORDS, UNREADABLE_INPUT, WRITE_VALUES, COMMIT_LONG_VALUES, SPECS_FILES, STATE_FILES,
    SPEC_STATE_FILES, STATE_REFUSAL, HOOK_SECONDS, RUN_PROCESS, SECRET_FILES, GH_VALUE_FLAGS, EDIT_VALUE_FLAGS,
    MERGE_VALUE_FLAGS, CannotCheck, OutOfTime, DryRun, CLOCK, run_in_time, within, git, head_branch, names,
    loop_branch, item_number, spec_folder, specs_paths, read, committed_file, secret_names, secret_paths,
    secret_refusal, write_json_atomically, subprocess_ok, check_clock, tick, TickingText, CHECK_EVERY, WORK,
)
from gate_ghwords import (  # noqa: F401
    PULL_URL, GRAPHQL_PATH, gh_repo, api_path, api_method, is_graphql, gh_slug, allowed_ansi, merge_target,
    merge_operand, pr_base, edit_target, api_values, CHECKS_REFUSAL, REVIEW_REFUSAL, APPROVE_REFUSAL, approves,
    api_bases, only_expansions, loop_refs, letters, flag_values,
)
from gate_shell import (  # noqa: F401
    ASSIGN, VARIABLE, WRAPPERS, CONFIG_ENV, GIT_ENV, XARGS_VALUES, PARALLEL_VALUES, FIND_RUNS, KEYWORDS, REDIRECT,
    HEREDOC, PROGRAM_SUFFIX, WINDOWS_PATH_CHAR, PROCESS_FILE, PLAIN_ENV, program_name, windows_word,
    keep_backslashes, split_words, words, comment_at, uncommented, ansi_quotes, redirect_end, simple_commands,
    split_heredocs, heredoc_substitutions, without_heredocs, expand, assigned, unwrapped, settled, carried,
    shell_arguments, inner_command, subcommand, option_pairs, drive_path, git_folder, cd_target, closing,
    substitutions, config_options, with_git_env, moved_to, stdin_push, PREVIOUS_FOLDER, CD_SEARCH, cd_search_path,
    cd_destinations, programs, placeholders, xargs_git_unreadable, GIT_CONFIG_VARIABLE, DECLARING,
    run_time_bindings, shell_words, words_after_a_built_subcommand, stdin_config,
)
from gate_gitconfig import (  # noqa: F401
    EXEC_OFF, INCLUDE_KEY, BARE_KEY, INCLUDE_REFUSAL, IFS_WORD, PROTECTED_TEXT, KEY_UNRESOLVED_REFUSAL,
    BACKSTOP_REFUSAL, config_pairs, config_alias, sets_hooks_path, writes_config, RUNTIME_PART, EXPANDED,
    SUBSTITUTED, unquoted_expansions, resplit, could_name, standalone, resolved_word, plain_config_read,
    config_unread_word, bare_write, plain_text, ifs_touched, assigned_names, LITERAL_WORD, literal, known_values,
    not_resolved, config_key_problem, SHELL_NAME, DYNAMIC, DYNAMIC_REFUSAL, dynamic_execution, config_write_in,
    only_held_literals, backstop, bare_option, widens_config, GUARDED_SECTION, GUARDED_KEY, guarded_key,
    CODE_KEY, CODE_SECTION, SUBMODULE_SECTION, SUBMODULE_UPDATE, CODE_OPTION_REFUSAL, LOCAL_IGNORED,
    code_key, code_setting,
    guarded_section, edits_in_place, removes_exec, skips_hooks, builtins,
    long_flags, abbreviates, injects_config,
    NEW_REPO_WORDS, NEW_REPO_SHORT, NEW_REPO_LONG, NEW_REPO_CONFIG_REFUSAL, NEW_REPO_TEMPLATE_REFUSAL,
    new_repo_options, code_pair, new_repo_refusals, inert_value, HELPER_KEY, HOOKS_KEY, HELPER_NAME,
)
from gate_gitrepo import (  # noqa: F401
    SHELL_SHEBANG, SUBSTITUTION, MODE_WORD, SCRIPT_LIMIT, OUTPUT_REFUSAL, EXTERNAL_REFUSAL, CONFIG_OPTION_REFUSAL,
    OUTPUT_WORDS, PACK_REFUSAL, REMOTE_REFUSAL, FILE_REFUSAL, GIT_DIR_REFUSAL, REPO_OPTION_REFUSAL, BUILT_REFUSAL,
    OUTSIDE_REFUSAL, moves_repo, in_git_dir, work_tree_top, path_arguments, outside_paths, two_paths_outside_a_repo,
    built_at_run_time, remote_names, file_options, outside_repo, network_attacks, git_attacks, known, stuck_repo,
    stuck_refusal, judges, judges_config, item_branch_known, refusable, nearest_folder, hooks_folders,
    alias_of, script_of, mentioned, read_script, operands, amends, moves_head, short_flags, written_paths,
    commit_subject, NONBLOCK, MESSAGE_BYTES, HEREDOC_OPERATOR, CAT_HEREDOC, heredoc_subject,
    directory_sources, sweep, default_names, outside_run, state_file, specs_projects, number_in_use, name_in_use,
    plain_name, feeds_writer, programs_flat, DRY_RUN_RECORD, recorded_sandboxes, dry_run_sandbox, inside, pushed_to,
    named_elsewhere, watching, watching_command, command_folders, folder_root, folder_projects, folder_record_error,
)
from gate_gitrefs import (  # noqa: F401
    HEADS, PROJECT_REF, CURRENT_BRANCH, named_branches, rewritten_ref, branch_switch, creates_from, local_branch,
    reads_head, foreign_tree, commit_event, push_config, push_remote, bare_specs, pushed_refs, push_flags,
    fetched_onto, push_operands, named_specs, reaches_default, current_branch_pushes, REMOTE_TRACKING, SHORT_TRACKING,
    tracks_default, tracking_update,
)
from gate_rules import (  # noqa: F401
    TESTS_COMMIT, FIXED, merging, foreign_merge, edited_by_run, base_ref, blob_of, automatic_tree, hand_edited,
    commit_message, rule_commit_attribution, working_file, rule_item_approval,
    rule_project_approved, approval_of, rule_item_approval2,
    rule_project_approved2, rule_project_lock2, read_item2, project_split, item_of, base_commit, tests_locks,
    rule_lock_file, has_lock, rule_tests_locked, rule_no_secret_files, rule_no_loop_files, rule_spec_first,
    rule_verified, rule_pushed, default_remote_ref, rule_base, named_bases, rule_item_base, rule_default_merge,
    rule_base_change, rule_specs_recorded, rule_lock_kept, rule_project_lock, project_branch, rule_final_pr2,
    rule_final_pr, check, deny,
)
from gate_hooks import (  # noqa: F401
    HOOK_MARK, HOOK_VERSION_LINE, HOOK_BUDGET, mark_hook_seen, lock_holder, break_stale_lock, hook_environment,
    HOOK_SCRIPT, HOOK_CHECKS, HOOKS_LIMIT, hooks_folder, hook_state, hook_version,
)
from gate_judge_core import (  # noqa: F401
    DEFAULT_REF, HOOK_CALL_REFUSAL, LINK_REFUSAL, WRAPPER_REFUSAL, HIDDEN_PUSH, REF_WRITERS, AFTER_SWITCH, FILTERS,
    WRITERS, EDITORS, READ_BY_WORDS, STDIN_GIT_REFUSAL, STDIN_CONFIG_REFUSAL, ENV_REFUSAL, PREFLIGHT_REPO_REFUSAL,
)
from gate_judge_git import (  # noqa: F401
    HOME_GIT_REFUSAL, LINK_TO_REFUSAL, PUSH_CONFIG, PUSH_CONFIG_REFUSAL, FETCH_CONFIG, FETCH_CONFIG_REFUSAL,
    forged_fetch, BOUNDARY_KEY, UNRESOLVED_REFUSAL,
    CONFIG_UNREAD_REFUSAL, CONFIG_ENV_REFUSAL, CONFIG_SCOPE_ENV, CONFIG_IFS_REFUSAL, SUBCOMMAND_REFUSAL,
    NOT_RESOLVED_REFUSAL, SETTINGS_REFUSAL, PERMISSION_PROGRAMS, HOME_PERMISSION_REFUSAL,
)
from gate_judge_specs import (  # noqa: F401
    SLUG, EXCLUDING, PYTHON_WRITE, PYTHON_STRING,
)
from gate_judge_gh import (  # noqa: F401
    REVIEW_ENDPOINT, GRAPHQL_REVIEW, MERGE_ENDPOINT, PULL_ENDPOINT, PULL_CREATE, PULL_EDIT, GRAPHQL_UPDATE,
    GRAPHQL_MERGE, GRAPHQL_REF, GRAPHQL_REF_ANY, CONTENTS_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CHECKS_ENDPOINT,
    GRAPHQL_CHECKS,
)
from gate_judge_core import JudgeCore
from gate_judge_git import JudgeGit
from gate_judge_specs import JudgeSpecs, held_state_files, state_parent  # noqa: F401
from gate_judge_gh import JudgeGh
from gate_judge_l2 import JudgeL2


class Judge(JudgeCore, JudgeGit, JudgeSpecs, JudgeGh, JudgeL2):
    """Judge one shell command text: every commit, pull request and merge in it, and every part it cannot read."""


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


FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def path_key(key):
    """Return how a file-tool input key names paths: "many" for one ending in paths, "one" for one ending in path or
    file, or target (any case), else ""."""
    name = key.lower() if isinstance(key, str) else ""
    return "many" if name.endswith("paths") else "one" if name.endswith(("path", "file")) or name == "target" else ""


def path_values(found, kind=""):
    """Return the value of every path key a file-tool input carries (path, file_path, paths, target, ...), nested
    ones too, and each item of a paths list; a value that is not text (a list under a one-path key) comes back as it
    is, so the caller refuses it."""
    if kind == "many" and isinstance(found, list):
        return [value for item in found for value in path_values(item, "one")]
    if kind:
        return [found]
    if isinstance(found, list):
        return [value for item in found for value in path_values(item)]
    if isinstance(found, dict):
        return [value for key, item in found.items() if item is not None for value in path_values(item, path_key(key))]
    return []


def file_judged(tool, path, repo):
    """Return the hook's refusal for a file-tool call on one of the loop's own state files, else nothing.

    The hook matcher sends Write, Edit, MultiEdit and NotebookEdit calls here; a tool it does not name is not seen.
    """
    if not path:
        return ""
    judge_ = Judge()
    judge_.start = repo
    target, how = os.path.expanduser(path), f"the {tool} tool"
    found = judge_.specs_files([target], repo, how) + gate_trust.protected([target], repo, how, known, hooks_folders)
    own = judge_.feature_session()
    found += gate_layout2.reach_findings([target], "", repo, own, how) if own else []
    return "Engineering loop: refused.\n" + "\n".join(f"- {item}" for item in found) if found else ""


POWERSHELL_REFUSAL = ("Engineering loop: refused. The loop's gate reads only Bash commands, not PowerShell, so it "
                      "cannot judge this one. Run it with the Bash tool.")


# The read-back runs before every shell command (make and npm run git); the person's step that records the settings is
# the one command it lets through, to its prompt.
ACCEPT_CONFIG = re.compile(r"\s*(?:python[\d.]*\s+)?\S*loop_gate\.py\s+accept-config(?:\s+--repo\s+\S+)?\s*\Z")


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


def person_steps(command, repo):
    """Return (script, words, folder) for each person's step a command runs, read as the gate reads it, wrappers and
    the scripts it runs included."""
    judge_ = Judge()
    judge_.run(command, repo)
    return list(dict.fromkeys((script, tuple(words), folder) for script, words, folder in judge_.steps))


def person_step_answer(payload, command, repo):
    """Send a person's step to the person's permission prompt with a one-use grant; return a refusal, or "" when it
    is no step or the prompt was asked for (the hook never answers allow)."""
    try:
        steps = person_steps(command, repo)
    except Exception as error:  # noqa: BLE001 - a step the gate cannot read is not sent to the prompt
        return ("Engineering loop: refused. The gate could not read whether this command runs a person's step "
                f"({type(error).__name__}: {error}).") if re.search(r"check_backlog|project_run", command) else ""
    if not steps:
        return ""
    if len(steps) > 1:
        return "Engineering loop: refused. Run one person's step per command, so the prompt names what you allow."
    script, words, folder = steps[0]
    refused = person_step.mode_refusal(payload.get("permission_mode"))
    if refused:
        return refused
    if person_step.LIVE.search(command) or any(person_step.LIVE.search(word) for word in words):
        return ("Engineering loop: refused. A person's step is allowed at the prompt only when its words are "
                "written out, with no $ or ` the shell would still change: the prompt must show what runs.")
    words = [os.path.expanduser(word) if word == "~" or word.startswith("~/") else word for word in words]
    try:
        person_step.write_grant(script, words, folder, command, payload.get("tool_use_id"), payload.get("session_id"))
    except OSError as error:
        return f"Engineering loop: refused. The grant for this person's step could not be written ({error})."
    decision = {"permissionDecision": "ask", "permissionDecisionReason": person_step.ask_reason(script, words)}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))
    return ""


def hook_text(name):
    """Return the exact text git-hooks install writes for a hook: the same script, pointing at this plugin's gate."""
    text = HOOK_SCRIPT.replace("__MARK__", HOOK_MARK).replace("__VERSION__", str(HOOK_VERSION))
    text = text.replace("__GATE__", shlex.quote(os.path.abspath(__file__)))
    return text.replace("__ARGS__", HOOK_CHECKS[name])


def raw_text(path):
    """Return a file's text with its line endings as written, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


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


def own_hook_state(path):
    """Return 'absent', 'foreign', 'broken' (an empty file, or ours but not executable) or 'ours' for a hook file.

    A symlink is foreign: the install never writes through one. An empty file holds nothing to lose.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return "absent"
    if not stat.S_ISREG(info.st_mode):
        return "foreign"
    if info.st_size == 0:
        return "broken"
    if hook_state(path) != "ours":
        return "foreign"
    return "ours" if os.access(path, os.X_OK) else "broken"


def write_hook(folder, name):
    """Write one hook to a new file in its folder, with its final mode, then replace the hook with it."""
    text = hook_text(name)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            os.chmod(temporary, 0o755)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, os.path.join(folder, name))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def git_hooks(args):
    """Install the optional git hooks in this clone, or say which are there; the person runs this, never an agent."""
    try:
        folder = hooks_folder(args.repo)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    states = {name: own_hook_state(os.path.join(folder, name)) for name in HOOK_CHECKS}
    gate = os.path.abspath(__file__)
    if args.action == "status":
        for name, state in states.items():
            shown = {"ours": "installed", "absent": "not installed", "foreign": "foreign hook present",
                     "broken": "broken (empty or not executable): install again"}[state]
            stale = "; but loop_gate.py is not at its path any more: install again" if (
                state == "ours" and f"GATE={shlex.quote(gate)}\n" not in (read(os.path.join(folder, name)) or "")
            ) else ""
            text = raw_text(os.path.join(folder, name)) if state == "ours" else None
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
    if os.path.islink(folder):
        print(f"refused: {folder} is a symlink; nothing was installed.", file=sys.stderr)
        return 1
    try:
        os.makedirs(folder, exist_ok=True)
        for name in HOOK_CHECKS:
            write_hook(folder, name)
            print(f"installed {os.path.join(folder, name)}")
    except OSError as error:
        print(f"error: a hook could not be written ({error}); a hook is either whole or as it was.", file=sys.stderr)
        return 1
    print(HOOKS_LIMIT)
    return 0


def pushed_branches(repo, text):
    """Return (loop branch or None, commit, local branch, remote branch) for each line of a pre-push hook's input.

    HEAD and @ as a local ref are the branch checked out; deletions are left out.
    """
    found, current = [], None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or ZEROS.match(parts[1]):
            continue
        if parts[0] in ("HEAD", "@") and current is None:
            current = head_branch(repo) or ""
        local = current if parts[0] in ("HEAD", "@") else re.sub(r"^refs/heads/", "", parts[0])
        remote = re.sub(r"^refs/heads/", "", parts[2])
        branch = next((name for name in (remote, local) if BRANCH.match(name or "")), None)
        found.append((branch, parts[1], local, remote))
    return found


def check_push(repo, lines):
    """Return the findings for every loop branch a push sends, each judged at the commit it sends."""
    findings = []
    for branch, commit, local, remote in pushed_branches(repo, lines):
        if BRANCH.match(local or "") and remote in default_names(repo):
            findings.append(f"{local}: a loop branch is pushed onto the default branch {remote}. It reaches the "
                            "default branch only through a pull request that is merged.")
        elif branch and git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", check=False):
            findings += [f"{branch}: {finding}" for finding in check(repo, "push", head=commit, branch=branch)]
    return findings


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
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # an unexpected failure is "could not check" (2), never "refused" (1)
        print(f"error: the check failed before it reached a verdict ({type(error).__name__}: {error})", file=sys.stderr)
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
