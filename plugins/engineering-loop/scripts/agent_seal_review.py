"""The quick path's stages read the reviewers' and the critic's sealed returns (agent_seal), never a file as found.

A run where the Agent hook was seen takes a report only from the seal: a missing one, or a saved file that differs
from what was saved from it, is "not reviewed". A run whose agents no hook sees (another agent program) has no seals;
its reports are taken as written and the pull request says so.
"""
import json
import os

import agent_seal
import check_coverage_quick as critic_check
import quick_context as context
import quick_prompt
import quick_seal
import run_log_reply
from collect_run_summary_findings import check_findings, tidy_findings
from loop_md import stop, write_atomic
from verify_record_base import text_sha256

UNSEALED = "The reviews are not sealed: no hook saw this run's agents, so who wrote their reports is not shown."


def hooked(spec_dir):
    """Say whether the Agent hook was seen in this run."""
    return bool(quick_seal.held(spec_dir).get("hooked"))


def agent(ctx, role, note=""):
    """Print the role's Agent call (quick_prompt) and record it as the one whose return counts."""
    prompt, inputs = quick_prompt.agent(ctx, role, note)
    target = quick_prompt.target_path(ctx, role) if quick_prompt.ROLES[role].findings else None
    agent_seal.ask(ctx.spec, role, quick_prompt.ROLES[role].agent, prompt, inputs, target=target,
                   reply=os.path.basename(quick_prompt.reply_path(ctx, role)), head=context.head(ctx.repo))


def ask_close(ctx):
    """Print the close reviewer's call and the next command."""
    agent(ctx, "close")
    by_hand = "" if hooked(ctx.spec) else ("   (ran already and nothing was saved: write its whole reply to "
                                           f"{context.shown_path(quick_prompt.reply_path(ctx, 'close'))} first)")
    print(f"then: {context.stage_command('ship')}{by_hand}")


def expect(spec_dir, roles):
    """Record which reviews this round waits for."""
    agent_seal.update(spec_dir, lambda record: record.update(expected=list(roles)))


def expected(spec_dir):
    """Return the reviews this round waits for, or []."""
    return agent_seal.held(spec_dir).get("expected", [])


def not_reviewed(role):
    """Stop: there is no sealed report of this role."""
    again = context.stage_command("check-task" if role != "close" else "ship")
    stop(f"not reviewed: no reply of the {role} agent is saved from its own return. Still running: wait for its notice "
         f"and run this again. Ended, or reviewed by an earlier version of the plugin: run {again} and start the agent "
         "it prints")


def changed(spec_dir, role):
    """Say whether the findings file saved from the role's sealed report is gone or differs."""
    record = agent_seal.held(spec_dir)
    saved = record.get("returned", {}).get(role, {}).get("saved")
    path = record.get("asked", {}).get(role, {}).get("target")
    return bool(saved) and (not os.path.isfile(path) or text_sha256(path) != saved)


def report(spec_dir, role):
    """Return the role's sealed return. One that is a whole report is settled: a later answer of the same agent is read
    only where the first was none (empty or refused), so nothing replaces a finding that was returned."""
    entry = agent_seal.held(spec_dir).get("returned", {}).get(role)
    if entry and entry.get("text") and whole(role, entry["text"]):
        return entry
    return agent_seal.latest(spec_dir, role)


def whole(role, text):
    """Say whether a text is a report a later stage can take: the critic's JSON, else findings and their count."""
    if role != agent_seal.CRITIC:
        return check_findings(tidy_findings(text)[0], f"findings-{role}.md")[0] is not None
    try:
        critic_check.parse(json.loads(agent_seal.critic_json(text)))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False
    return True


def sealed_report(ctx, role):
    """Return the role's sealed entry, or None where the run has no seal for it and the reply file is read."""
    if not hooked(ctx.spec):
        return None
    entry = report(ctx.spec, role)
    if entry and entry.get("unreadable"):
        return None  # the client delivered no report the hook can read: as in a run with no hook
    if not entry or not entry.get("text"):
        not_reviewed(role)
    return entry


def save_reply(ctx, role):
    """Save a reviewer's sealed report as its findings file; return the file. A refused or missing report stops here,
    and nothing is saved: the same agent answers again. Only a run with no seals reads the reply file as it is."""
    path, reply = quick_prompt.target_path(ctx, role), quick_prompt.reply_path(ctx, role)
    entry = sealed_report(ctx, role)
    if entry:
        path = agent_seal.held(ctx.spec)["asked"][role]["target"]
        if entry.get("from") == run_log_reply.digest(entry["text"]):
            if changed(ctx.spec, role):
                stop(f"not reviewed: {context.shown_path(path)} changed or is gone after the {role} report was saved. "
                     f"Run {context.stage_command('check-task')} and start the agent it prints")
            return path
        os.makedirs(os.path.dirname(reply), exist_ok=True)
        write_atomic(reply, entry["text"] + "\n")
    elif os.path.exists(reply) or not os.path.exists(path):
        run_log_reply.refresh(ctx.spec, reply)
    if os.path.exists(path) and not os.path.exists(reply):
        return path
    if not os.path.exists(reply):
        stop(f"no reply of the {role} agent is saved ({context.shown_path(reply)}). Still running: wait for its "
             "notice and run this again. Ended: ask the same agent for its whole reply again (SendMessage), write it "
             "there unchanged, and run this command again")
    code, out = context.run("collect_run_summary.py", "save-findings", ctx.spec, path, "--file", reply,
                            repo=ctx.repo)
    print(out.strip())
    if code:
        refuse(ctx, role, reply, entry)
    os.remove(reply)
    if entry:
        agent_seal.update(ctx.spec, lambda record: record["returned"][role].update(
            saved=text_sha256(path), **{"from": run_log_reply.digest(entry["text"])}))
    return path


def refuse(ctx, role, reply, sealed):
    """Stop on a report `save-findings` refused, naming who answers again."""
    then = ("A report written by hand is not taken: if it is still refused, run "
            f"{context.stage_command('check-task')} for a new reviewer" if sealed else
            "Only if it is refused unchanged, write the corrected reply to that file first")
    stop(f"REFUSED: nothing saved. The reply is {context.shown_path(reply)}; send the same {role} agent the refusal "
         "above (SendMessage) and run this command again. " + then)


def problem(spec_dir):
    """Return why the round's reviews do not stand for a later stage, or None."""
    if not hooked(spec_dir):
        return None
    returned = agent_seal.held(spec_dir).get("returned", {})
    for role in expected(spec_dir) or ["review"]:
        entry = returned.get(role, {})
        if entry.get("unreadable"):
            continue
        if not entry.get("saved") or changed(spec_dir, role):
            return f"not reviewed: the {role} report is missing, not saved, or its file changed after it was saved"
    return None


def closed(spec_dir, head):
    """Say whether the close review of this commit returned and its saved file, if any, still stands."""
    record = agent_seal.held(spec_dir)
    return (record.get("asked", {}).get("close", {}).get("head") == head and "close" in record.get("returned", {})
            and not changed(spec_dir, "close"))


def critic(ctx):
    """Return the critic's sealed report for spec.md and plan.md as they are now, '' when one is to be asked, and None
    where this run has no seals."""
    if not hooked(ctx.spec):
        return None
    entry = report(ctx.spec, agent_seal.CRITIC)
    if entry and entry.get("unreadable"):
        return None
    if not entry or not entry.get("text") or entry.get("about") != critic_check.hashes(ctx.spec):
        return ""
    return "" if entry.get("refused") == run_log_reply.digest(entry["text"]) else entry["text"]


def refuse_critic(ctx, sealed, path):
    """Stop on a critic report that is not its JSON. A sealed one is noted: unless the agent gives another, a new
    critic is asked."""
    if sealed:
        agent_seal.update(ctx.spec, lambda record: record["returned"][agent_seal.CRITIC].update(
            refused=run_log_reply.digest(sealed)))
        stop("REFUSED: the critic's report is not its JSON review; nothing was saved. Send the same critic agent "
             "this line (SendMessage) and run brief again; if it gives no other report, brief asks a new critic")
    stop(f"REFUSED: the critic's reply ({context.shown_path(path)}) is not its JSON review; nothing was saved. "
         "Send the same critic agent this line (SendMessage) and run brief again; only if it is refused "
         "unchanged, write its new reply to that file first")


def named(spec_dir):
    """Return the lines of the pull request body that keep every finding of the reviews named, fixed or not."""
    if not hooked(spec_dir):
        return [UNSEALED]
    return [f"- {role}: {row}" for role, row in agent_seal.held(spec_dir).get("named", [])]
