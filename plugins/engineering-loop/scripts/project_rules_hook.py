"""Answer a PreToolUse, PostToolUse or Stop hook about the repository's written rules; on any doubt, say nothing."""
import json
import os
import re
import sys
import threading
import unicodedata

import project_rules_act as act
import project_rules_state as state

DEADLINE = 2.0
MAX_RULE = 240
TEXTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project_rules_texts.json")
SIGNED = re.compile(r"\bcommit\b[^\n;&|]*?\s(?:-[a-ln-zA-Z]*s[a-zA-Z]*|--signoff)\b")
SUBJECTS = {"sign-off": r"sign(?:ed)?[- ]?off|--signoff", "force": r"forc"}


def clean(text):
    """Return text from a repository or a command as one line of plain words: no control characters, no markup."""
    text = "".join(" " if unicodedata.category(char)[0] == "C" or char in "\u2028\u2029" else char for char in text)
    text = re.sub(r"[`*<>\[\]]", "", text).replace('"', "'")
    return " ".join(text.split())[:MAX_RULE]


def texts():
    """Return the texts."""
    with open(TEXTS, encoding="utf-8") as handle:
        return json.load(handle)


def fill(template, **slots):
    """Put the cleaned values into the __SLOT__ words, in one pass, so a value cannot name a slot."""
    return re.sub(r"__([A-Z]+)__", lambda found: clean(str(slots[found[1].lower()])), template)


def quoted(template, rule, **slots):
    """Fill a text that quotes a rule."""
    return fill(template, file=rule["file"], line=rule["line"], rule=rule["sentence"], **slots)


def before(event, path, record):
    """Return the answer to a tool call that is about to run, or None."""
    tool, data = event.get("tool_name"), event.get("tool_input") or {}
    cwd = event.get("cwd") or os.getcwd()
    hits, notes, change, known = [], [], False, {}

    def rules_of(root):
        if root not in known:
            known[root] = state.rules(root)
        return known[root]

    if tool == "Bash":
        hits = act.bash(data.get("command") or "", cwd, rules_of)
    elif tool in act.EDITS:
        target = os.path.join(cwd, data.get("file_path") or "")
        root = act.find_root(os.path.dirname(target))
        rules = rules_of(root) if root else []
        if rules:
            hits, notes = act.edit(tool, data, root, rules)
            change = any(rule["kind"] != "note" for rule in rules) and act.relative(os.path.realpath(target), root)
    hits = [one for one in hits if one["key"] not in record.get("approved", [])]
    words = texts()
    context = [words["A"]] if change and not record.get("noted") else []
    shown = record.get("shown", [])
    for rule, name in notes:
        key = f"{rule['file']}:{rule['line']}"
        if key not in shown:
            shown = shown + [key]
            context.append(quoted(words["C"], rule, path=name))
    if not hits and not context:
        return None
    denied = [one for one in hits if one["decision"] == "deny"]
    chosen = denied or hits
    for one in chosen:
        record.setdefault("asked", []).append({**one, "use": event.get("tool_use_id"), "ran": False, "told": False})
    record.update(noted=record.get("noted") or bool(change), shown=shown)
    state.save(path, record)
    out = {"hookEventName": "PreToolUse"}
    if context:
        out["additionalContext"] = "\n".join(context)
    if chosen:
        template = words["B_signoff" if denied else "B"]
        out["permissionDecision"] = "deny" if denied else "ask"
        out["permissionDecisionReason"] = "\n".join(
            quoted(template, one["rule"], action=one["action"]) for one in chosen)
    return {"hookSpecificOutput": out}


def after(event, path, record):
    """Note that an asked action ran, or that a refused commit was made again with its sign-off."""
    asked = record.get("asked", [])
    command = (event.get("tool_input") or {}).get("command") or ""
    changed = False
    for one in asked:
        if one["decision"] == "ask" and one["use"] and one["use"] == event.get("tool_use_id"):  # no id names no call
            one["ran"] = changed = True
            if one["rule"]["kind"] in ("path", "deps"):
                record.setdefault("approved", []).append(one["key"])
        elif one["decision"] == "deny" and not one["ran"] and SIGNED.search(command):
            one["ran"] = changed = True
    if changed:
        state.save(path, record)


def omitted(subject, message):
    """Say whether the last message never names the subject."""
    base = subject.rstrip("/").rsplit("/", 1)[-1]
    pattern = SUBJECTS.get(subject) or rf"(?<![\w-])(?:{re.escape(subject)}|{re.escape(base)})(?![\w-])"
    return not re.search(pattern, message, re.IGNORECASE)


def stop(event, path, record):
    """Tell the person what was seen; ask once for the last message to say it when it leaves the subject out."""
    fresh = [one for one in record.get("asked", []) if not one["told"]]
    if not fresh:
        return None
    words, person, reasons = texts(), [], []
    message = event.get("last_assistant_message")
    for one in fresh:
        one["told"] = True
        seen = ("repaired" if one["ran"] else "refused") if one["decision"] == "deny" else \
            ("ran" if one["ran"] else "not_run" if one["use"] else "unknown")
        fact = fill(words["seen"][seen], action=one["action"])
        line = quoted(words["person"], one["rule"], fact=fact)
        if line not in person:
            person.append(line)
        if seen != "repaired" and isinstance(message, str) and omitted(one["subject"], message):
            reasons.append(quoted(words["D"], one["rule"], fact=fact))
    state.save(path, record)
    out = {"systemMessage": "\n".join(person)}
    if reasons and not event.get("stop_hook_active"):
        out.update(decision="block", reason="\n".join(dict.fromkeys(reasons)))
    return out


def handle(event):
    """Return the answer to one hook event, or None."""
    session = event.get("session_id")
    if not session:
        return None
    name = event.get("hook_event_name")
    path = state.place("rules-sessions", session)
    record = state.load(path)
    if name == "PreToolUse":
        return before(event, path, record)
    if name == "PostToolUse" and record:
        after(event, path, record)
    elif name == "Stop":
        return lean(event, stop(event, path, record) if record else None)
    return None


def card_printed(event):
    """Say whether a setup card was printed in this session and nobody has looked yet if the person saw it."""
    return bool(state.load(state.place("rules-sessions", "card " + event["session_id"])).get("printed"))


def lean(event, answer):
    """Add to a Stop answer what a lean run's last message says beyond its facts; any doubt adds nothing."""
    reason = ""
    try:
        import lean_end_say
        reason = lean_end_say.check(event)
        if not reason and card_printed(event):
            import onboard_card
            reason = onboard_card.dropped(event)
    except BaseException:  # noqa: BLE001 - nothing that cannot be read holds a session
        return answer
    if not reason:
        return answer
    held = answer or {}
    return {**held, "decision": "block", "reason": "\n\n".join(filter(None, [held.get("reason"), reason]))}


def main():
    """Read the event and print the answer; an error or two seconds gone is silence, and the exit is always 0."""
    timer = threading.Timer(DEADLINE, os._exit, (0,))
    timer.daemon = True
    timer.start()
    try:
        answer = handle(json.loads(sys.stdin.buffer.read().decode("utf-8", "replace")))
        if answer:
            sys.stdout.write(json.dumps(answer))
            sys.stdout.flush()
    except BaseException:  # noqa: BLE001 - this hook fails open: it never answers for the gate
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
