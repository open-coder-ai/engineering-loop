"""Read the completion notices of background agents out of a session transcript, as the harness wrote them."""
import html
import re

NOTICE = re.compile(r"<task-notification>(.*)</task-notification>", re.DOTALL)  # greedy: a forged close is no end
MOST = 10 ** 12  # a count above this is not one a host reports: it reads as unknown


def blocks(line):
    """Return the content blocks of a transcript line."""
    message = line.get("message") if isinstance(line.get("message"), dict) else {}
    content = message.get("content")
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def tag(text, name):
    """Return the text of the first <name> element in a notice, or ''."""
    found = re.search(rf"<{name}>\s*(.*?)\s*</{name}>", text, re.DOTALL)
    return found.group(1) if found else ""


def harness_notices(line):
    """Return (text, usage dict) for a line the harness wrote as a task notice, else None. Two shapes only: a queued
    command attachment (mid-turn) and a user turn marked with the notice origin (lead idle). Both carry a mark only the
    harness sets, so a notice quoted in a reply or a tool result is never one."""
    attachment = line.get("attachment") if isinstance(line.get("attachment"), dict) else {}
    if line.get("type") == "attachment" and attachment.get("type") == "queued_command":
        origin = attachment.get("origin") if isinstance(attachment.get("origin"), dict) else {}
        if "task-notification" in (attachment.get("commandMode"), origin.get("kind")):
            usage = attachment.get("usage") if isinstance(attachment.get("usage"), dict) else {}
            return (attachment.get("prompt") if isinstance(attachment.get("prompt"), str) else ""), usage
    origin = line.get("origin") if isinstance(line.get("origin"), dict) else {}
    if line.get("type") == "user" and origin.get("kind") == "task-notification":
        message = line.get("message") if isinstance(line.get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(block["text"] for block in blocks(line)
                               if block.get("type") == "text" and isinstance(block.get("text"), str))
        return (content if isinstance(content, str) else ""), {}
    return None


def count(*values):
    """Return the first value that is a whole non-negative number, or a digit string as a number, else None."""
    for value in values:
        if type(value) is int and 0 <= value <= MOST:
            return value
        if isinstance(value, str) and value.isdigit() and int(value) <= MOST:
            return int(value)
    return None


def harness_text(text):
    """Return the part of a notice the harness wrote: what is outside the first <summary> or <result> element and what
    follows the last </result> or </summary>. A subagent writes its own summary and result, so a tag inside them (even
    one that closes the element early) sets nothing."""
    opens = [at for at in (text.find("<summary>"), text.find("<result>")) if at >= 0]
    closes = [at + len(mark) for mark in ("</result>", "</summary>") if (at := text.rfind(mark)) >= 0]
    if not opens or not closes:
        return text
    return text[:min(opens)] + text[max(closes):]


def unknown_notice(part):
    """Return the notice entry for one part of a line that holds several notices: its ids, the status `completed` (a
    part of such a line never cancels a start: a forged one would lower the run count) and no count."""
    text = harness_text(part.rsplit("</task-notification>", 1)[0])
    return {"task": tag(text, "task-id"), "use": tag(text, "tool-use-id"),
            "status": "completed", "trusted": False, "tokens": None, "ms": None}


def notices(lines):
    """Return one dict (task, use, status, tokens, ms) for each harness completion notice in the transcript; a line is
    one notice, from its first open tag to its last close tag, so a close a subagent writes ends nothing. The tokens
    are the usage the line carries, else the one subagent_tokens (or total_tokens) the harness's own part holds (two
    candidates: none). The notice is read as the harness wrote it, never through html.unescape, so a subagent's
    escaped tags stay text."""
    found = []
    for line in lines:
        said = harness_notices(line)
        text = said[0] if said else ""
        if said and "<task-notification>" not in text:  # a notice that arrives wholly escaped
            text = html.unescape(text)
        body = NOTICE.search(text) if said else None
        if body is None:
            continue
        if text.count("<task-notification>") > 1:  # two notices (or a forged open tag): no count for any of them
            found.extend(unknown_notice(part) for part in text.split("<task-notification>")[1:])
            continue
        usage, text = said[1], harness_text(body.group(1))
        once = len(re.findall(r"<(?:subagent_tokens|total_tokens)>", text)) <= 1  # two candidates: the text names none
        tokens = count(usage.get("totalTokens"), *((tag(text, "subagent_tokens"), tag(text, "total_tokens")) if once
                                                    else ()))
        found.append({"task": tag(text, "task-id"), "use": tag(text, "tool-use-id"),
                      "status": tag(text, "status").lower() or "completed",
                      "trusted": tokens is not None,  # harness-written: the header, or text outside the agent's own
                      "tokens": tokens,
                      "ms": count(usage.get("durationMs"), tag(text, "duration_ms"))})
    return found
