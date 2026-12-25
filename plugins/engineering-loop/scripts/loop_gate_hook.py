"""Judge a shell command and a pre-tool hook event: judge, judged, hook, hook_judged, hook_event_judged and refuse (H5
split of loop_gate.py)."""
import json

import gate_mcp_lean
import gate_agents
import gate_bootstrap
import gate_confread
import gate_has_project
import gate_last_net
import gate_lines
import gate_once
import gate_readings
import gate_seen
import gate_trust
import gate_unread
import gate_values
import loop_paths
from gate_base import CLOCK, UNREADABLE_INPUT, WINDOWS, DryRun, OutOfTime, phase, within
from gate_last_net import TIMEOUT_ADVICE, late_note, more_time, spent_note
from gate_gitrepo import judges, known, watching, watching_command
from gate_hooks import HOOK_BUDGET, mark_hook_seen
from gate_rules import deny
from gate_shell_split import without_heredocs
from gate_unlinked import powershell_names_known, powershell_paths, unlinked_refusal
from loop_gate_hookio import (
    FILE_TOOLS, accepts_config, POWERSHELL_REFUSAL, bootstrap_answer, file_judged, path_values, person_step_answer,
    websocket_monitor,
)
from loop_gate_judge import Judge
from loop_md import stdin_text


SPLIT_SECONDS, PERSON_SECONDS, UNLINKED_SECONDS = 2, 3, 3  # each cheap check's own, after the hook's time is used
MOST_BYTES = 128 * 1024  # of a command the gate reads
MOST_UNCUT = 16 * 1024  # of it outside heredoc bodies, where no signal can stop a long reading (Windows)
PLAIN_WAY = " Write the text to a file with the file tool and pass the file."


def unreadable_at_once(command):
    """Return why a command is refused before anything reads it, else "": a NUL a shell may drop, or a length whose
    reading could outlast the hook's time."""
    if "\0" in command:
        return "Engineering loop: refused. The command holds a NUL character, which a shell may drop." + PLAIN_WAY
    size = len(command.encode("utf-8", "surrogatepass"))
    if size > MOST_BYTES:
        return ("Engineering loop: refused. The gate could not finish checking this command: it is longer than "
                f"{MOST_BYTES // 1024} KB." + PLAIN_WAY)
    if not gate_last_net.CUTS and size > MOST_UNCUT and len(without_heredocs(command).encode(
            "utf-8", "surrogatepass")) > MOST_UNCUT:
        return (f"Engineering loop: refused. The command holds more than {MOST_UNCUT // 1024} KB outside heredoc "
                "bodies." + PLAIN_WAY)
    return ""


def still_asked(payload, tool, command, repo):
    """The later, cheap checks after a judging that failed where the loop does not judge: the failure itself is a pass
    there, and these still have their say."""
    reason = ""
    if tool in (None, "Bash"):
        with more_time(PERSON_SECONDS), phase("checking a person's step"):
            reason = person_step_answer(payload, command, repo)
    if not reason and tool in (None, "Bash", "Monitor"):
        with more_time(UNLINKED_SECONDS):
            reason = unlinked_refusal(command, repo)
    return reason


def judge(command, cwd):
    """Return the loop's findings for a shell command, read as typed, with its values written out, and with its
    substitutions as single words (gate_values.judged)."""
    return gate_values.judged(command, cwd, judge_typed)


def judge_typed(command, cwd):
    """Return the findings of one text: refusals for what breaks a rule or cannot be read.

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
            found += judge_typed(command, cwd)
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
    """Judge a pre-tool hook event read from stdin (hook_judged), answering in the client's time (gate_last_net)."""
    return gate_last_net.answered(hook_judged)


def hook_judged():
    """Judge a pre-tool hook event read from stdin, with git's answers kept for this one call only: the caches are
    set and cleared here, so none outlives the call, however it ends."""
    gate_trust.CACHE, loop_paths.GIT_CACHE, gate_once.CACHE = {}, {}, {}
    try:
        return hook_agent_judged() if gate_agents.named(gate_agents.STATE["agent"]) else hook_event_judged()
    finally:
        gate_trust.CACHE = loop_paths.GIT_CACHE = gate_once.CACHE = None


def hook_agent_judged():
    """Judge each tool call in another agent's hook input read from stdin as Claude Code's, up to the first refusal."""
    try:
        found = gate_agents.calls(gate_agents.STATE["agent"], json.loads(stdin_text()))
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        deny(UNREADABLE_INPUT)
        return 0
    for payload in found:
        hook_event_judged(payload)
        if gate_agents.STATE["denied"]:
            break
    return 0


def hook_event_judged(payload=None):
    """Judge the shell command in a pre-tool hook event (payload, else the one read from stdin); say nothing unless it
    is refused.

    Input the gate cannot read (empty, malformed, no command for a Bash or PowerShell call) is refused, not allowed.

    A failure while judging refuses the command where the loop judges commits or a dry run holds the folder. A
    PowerShell tool call is refused there, unread, because the gate reads only POSIX shell; elsewhere it passes.
    """
    try:
        payload = json.loads(stdin_text()) if payload is None else payload
        tool = payload.get("tool_name")
        repo = payload.get("cwd") or "."
        command = payload["tool_input"]["command"] if tool in (None, "Bash", "PowerShell", "Monitor") \
            and not websocket_monitor(payload) else ""
        if tool in FILE_TOOLS and not isinstance(payload["tool_input"], dict):
            raise TypeError("the tool input is not an object")
        targets = path_values(payload["tool_input"]) if tool in FILE_TOOLS else []
        if isinstance(command, str) and (refused := unreadable_at_once(command)):
            deny(refused)
            return 0
        patched = gate_agents.shell_patch_paths(command) if tool in (None, "Bash") else []
        if not isinstance(command, str) or not isinstance(repo, str) \
                or not all(isinstance(item, str) and "\0" not in item for item in [*targets, *patched]):
            raise TypeError("the command or folder is not text")
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        deny(UNREADABLE_INPUT)
        return 0
    reason, timed_out, unjudged = "", False, False
    try:
        with within(HOOK_BUDGET):
            with phase("counting the call"):
                mark_hook_seen(repo, payload.get("session_id"))
            with phase("checking the repo's place"):
                moved = gate_trust.moved_top(repo, known)
            if moved:
                refuse(moved, repo, payload, ["moved-top"])
                return 0
            with phase("reading git's settings"):
                changed = [] if tool not in (None, "Bash", "Monitor") or accepts_config(command, repo) \
                    else gate_confread.findings(repo, known)
            if changed:  # a protected git setting differs from what the gate first read (gate_confread)
                refuse("Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in changed), repo, payload,
                       ["config-changed"])
                return 0
            guarded = watching(repo)
            if tool == "PowerShell":
                with phase("reading the PowerShell call's paths"):
                    named = "" if guarded else powershell_names_known(command, repo)
                    state = "" if guarded else "\n".join(dict.fromkeys(
                        file_judged(tool, word, repo) for word in powershell_paths(command))).strip()
                if guarded or named:
                    refuse(POWERSHELL_REFUSAL, repo, payload, ["powershell"])
                elif state:  # a path the call names is one of the loop's own state files
                    refuse(state, repo, payload, gate_seen.rule_ids(state) or ["gate-refusal"])
                return 0
            facts = None
            try:
                with phase("judging the command"):
                    facts = gate_bootstrap.candidate(command, repo, payload.get("permission_mode")) \
                        if tool in (None, "Bash") else None
                    gate_bootstrap.ACTIVE["facts"] = facts
                    reason = "\n".join(dict.fromkeys(file_judged(tool, item, repo) for item in targets)).strip() \
                        if tool in FILE_TOOLS else judged(command, repo)
                    if str(tool).startswith("mcp__") and known(repo):
                        reason = gate_mcp_lean.refusals(tool, payload.get("tool_input") or {}, repo)
                    if patched:  # a patch given to a shell writes the files it names: judged as a file tool's write
                        reason = "\n".join(dict.fromkeys([reason, *(file_judged("apply_patch", item, repo)
                                                                      for item in patched)])).strip()
            except Exception as error:  # noqa: BLE001 - whatever went wrong, the hook still answers
                missing = isinstance(error, gate_has_project.AddOnMissing)  # never a reason to let a call through
                must = guarded or missing or isinstance(error, (RecursionError, MemoryError))
                with more_time(SPLIT_SECONDS):  # a spent clock must not read as "a folder the loop judges"
                    unjudged = tool not in FILE_TOOLS and not (must or watching_command(command, repo))
                reason = "" if unjudged else f"Engineering loop: refused. {error}" if missing else (
                    "Engineering loop: refused. The gate could not finish checking this command "
                    f"({type(error).__name__}: {error}). Where the loop judges commits, what it cannot check "
                    "it refuses. " + (TIMEOUT_ADVICE + spent_note(HOOK_BUDGET) if CLOCK["expired"] else
                                      "Run it again, or ask a person."))
                if not missing and late_note():
                    reason = f"Engineering loop: refused. {late_note()}"
                timed_out = bool(CLOCK["expired"])
            gate_bootstrap.ACTIVE["facts"] = None
            if unjudged:
                reason = still_asked(payload, tool, command, repo)
            if not (unjudged or reason) and tool in (None, "Bash"):
                with phase("checking a person's step"):
                    reason = person_step_answer(payload, command, repo)
            if not (unjudged or reason) and CLOCK["expired"]:  # a question out of time is no answer to allow on
                reason = "Engineering loop: refused. " + (late_note() or (
                    "The gate ran out of time while it checked this command. Where the loop judges commits, what it "
                    "cannot check it refuses. " + TIMEOUT_ADVICE + spent_note(HOOK_BUDGET)))
                timed_out = True
            if not (unjudged or reason) and not guarded and tool in (None, "Bash", "Monitor"):
                reason = unlinked_refusal(command, repo)  # a loop/ branch the gate has no link for
            if not (unjudged or reason) and facts:  # the bootstrap push goes to the prompt, after every refusal
                reason = bootstrap_answer(facts)
    except gate_has_project.AddOnMissing as error:
        reason = f"Engineering loop: refused. {error}"
    except Exception as error:  # noqa: BLE001 - the clock or the first look failed
        reason = f"Engineering loop: refused. The gate failed before it could look ({type(error).__name__}: {error})."
    if reason:
        refuse(reason, repo, payload, ["timeout"] if timed_out else gate_seen.rule_ids(reason) or ["gate-refusal"])
    return 0


def refuse(reason, repo, payload, ids):
    """Print a refusal, then count it under its rule ids for the call's session (gate_hooks.mark_hook_seen): the ids
    only, never the command, so the record says which rule refused and how often, not what was run."""
    deny(reason)
    try:
        mark_hook_seen(repo, payload.get("session_id"), denied=ids)
    except Exception:  # noqa: BLE001 - the count never changes the answer, which is already given
        pass
