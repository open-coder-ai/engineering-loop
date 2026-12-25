"""A reviewer's findings file and the close review, held to what the reviewer itself returned (agent_seal_review)."""
import re

import agent_seal
from agent_seal_review import AGAIN, CLOSE, KEY, READERS, answer, place, record_of, required, same_head

VERDICTS = re.compile(r"(?m)^[ \t]*#*[ \t]*Verdicts[ \t]*:?[ \t]*$")
ANSWERED = re.compile(r"^[ \t>*-]*evidence \d+\s*:")


def findings_said(text):
    """Return (the reply read as save-findings reads it, its counts or None when it is not a findings reply)."""
    from collect_run_summary_findings import check_findings, tidy_findings
    reply = VERDICTS.split(text or "")[0]
    if not reply.strip():
        return "", None
    tidy = tidy_findings(reply.rstrip() + "\n")[0]
    return tidy, check_findings(tidy, "findings-reply.md")[0]


def decisive(text):
    """Return the rows of a findings text that say no: each blocking row, and each evidence answer."""
    from collect_run_summary_findings import blocking_lines, file_lines
    return [" ".join(line.split()) for line in [*blocking_lines(text),
                                                *(line for line in file_lines(text) if ANSWERED.match(line))]]


def seal_for(spec_dir, rel):
    """Return the seal of a findings file: its own, or that of the cut round it recovers."""
    from collect_run_summary_findings import recovery
    seals = record_of(spec_dir).get(KEY, {})
    if rel in seals:
        return seals[rel]
    for named, entry in seals.items():
        found = recovery(spec_dir, named) if named.endswith(".md") else None
        if found and found[1] == rel:
            return entry
    return None


def saved_refusal(spec_dir, agent, file, text):
    """Return why a findings text may not be saved or recorded as this reviewer's, or ''."""
    if agent is not None and agent not in READERS or not required(spec_dir):
        return ""
    entry = seal_for(spec_dir, place(spec_dir, file))
    if agent is None and not entry:  # which agent it is for, only its seal says here
        return ""
    agent = agent or entry["agent"]
    mine = decisive(text)
    reply, counts = findings_said(answer(entry)) if entry else ("", None)
    lost = [row for row in decisive(reply) if row not in mine]
    if lost:
        return (f"the agent's own answer has a row this file lacks or words otherwise: {lost[0][:120]!r}. "
                "Save its reply unchanged.")
    if mine or counts is not None and not agent_seal.refuses(reply):
        return ""
    return ("no yes of this agent is sealed for this file (it was not the plugin's own agent, or its answer is not "
            f"in the findings format). {AGAIN.format(agent=agent)}")


def unsaved_refusal(spec_dir, agent, file, text):
    """Return saved_refusal for a text about to be saved: the start in the run log says whose file it is."""
    if not required(spec_dir):
        return ""
    from collect_run_summary_log import load_or_empty
    rel = place(spec_dir, file)
    named = [event for event in load_or_empty(spec_dir)
             if event["kind"] == "start" and event.get("findings_file") == rel]
    agent = named[-1].get("agent") if named else agent
    return saved_refusal(spec_dir, agent, file, text)


def typed_refusal(spec_dir, agent, blocking):
    """Return why a reviewer's return may not be recorded as nothing blocking from typed counts, or ''."""
    if agent not in READERS or blocking != 0 or not required(spec_dir):
        return ""
    return "a review's yes is read from its findings file (--findings-file), not from typed counts"


def check_return(spec_dir, file, text, agent=None):
    """Return check_findings' answer for a findings file about to count, refusing one that is not the reviewer's."""
    from collect_run_summary_findings import check_findings
    counts, message = check_findings(text, file)
    if counts is None:
        return counts, message
    why = saved_refusal(spec_dir, agent, file, text) if agent else unsaved_refusal(spec_dir, None, file, text)
    return (None, f"findings: REFUSED ({why})") if why else (counts, message)


def close_answer(spec_dir, head):
    """Return (the close reviewer's sealed reply for head, why it cannot be read or None)."""
    for entry in record_of(spec_dir).get(KEY, {}).values():
        if entry["agent"] == CLOSE and entry.get("head") and same_head(entry["head"], head):
            reply, counts = findings_said(answer(entry))
            if counts is not None and not agent_seal.refuses(reply):
                return reply, None
    return "", (f"no answer of the plugin's close security reviewer is sealed for head {head}; "
                f"{AGAIN.format(agent=CLOSE)}")
