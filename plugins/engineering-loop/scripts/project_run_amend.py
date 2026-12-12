"""Text pieces of an amendment, a re-pin and a cancel."""
import hashlib
import json
import os
import re

import approval_chain
import check_backlog
import project_verify
from project_run_base import now, read


def read_exact(path):
    """Return a file's text with its line endings as they are (CRLF stays CRLF), or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def amendment_block(split):
    """Return (number, text) of the last `## A<n>:` block of the split's amendments.md, or None when it has none."""
    blocks = re.findall(r"^## A(\d+):[^\n]*\n(.*?)(?=^## |\Z)", read(os.path.join(split, "amendments.md")) or "",
                        re.MULTILINE | re.DOTALL)
    return (int(blocks[-1][0]), blocks[-1][1]) if blocks else None


def block_field(block, label):
    """Return what a `- Label: value` line of an amendment block says, or ''."""
    found = re.search(rf"^- {label}:[ \t]*(.*)$", block, re.MULTILINE)
    return found.group(1).strip() if found else ""


def changed_names(block):
    """Return the names the block's `Features changed` field holds, over its continuation lines, in any separator."""
    found = re.search(r"^- Features changed:(.*?)(?=^- |^## |\Z)", block, re.MULTILINE | re.DOTALL)
    return set(re.findall(r"[\w.-]+", found.group(1))) if found else set()


def files_changed(status, new):
    """Return the files that differ between the approval the amendment opened under and the new one, as a line.

    The earlier files map is the one amend recorded as `previous_files`; it is used only when it hashes to the pin, so
    a hand edit of status.json cannot put other files in what a person reads before allowing the re-pin.
    """
    old = (status.get("amending") or {}).get("previous_files")
    if not isinstance(old, dict) or approval_chain.content_of(json.dumps({"files": old})) != status["approval"]:
        return "not recorded for this amendment (amend writes them with the amendment)"
    new = new if isinstance(new, dict) else {}
    found = [(name, "added") for name in new if name not in old] + [(name, "removed") for name in old
                                                                     if name not in new] + [
        (name, "changed") for name in new if name in old and new[name] != old[name]]
    return ", ".join(f"{shown_name(name)} ({how})" for name, how in sorted(found)) or "none"


def shown_name(name):
    """Return a file name with every control character (a newline and a tab too) as a visible \\x escape."""
    return "".join(f"\\x{ord(one):02x}" if one in "\t\n" else project_verify.visible(one) for one in str(name))


AMEND_RULE = check_backlog.AMEND_RULE


def amend_skeleton(number, previous, states):
    """Return the block amend appends to amendments.md: the facts it writes, and placeholders for the person to fill.

    `states` maps each feature to its state in status.json; check_backlog.amendment_findings refuses the block while a
    placeholder is left. Merged features change only by a new feature; the others, parked and failed ones too, may be
    amended.
    """
    merged = [name for name, state in states.items() if state == "merged"]
    open_ones = [f"{name} ({state})" for name, state in states.items() if state != "merged"]
    title, what, why, changed, covers = check_backlog.AMEND_PLACEHOLDERS
    return (f"## A{number}: {title}\n- Date: {now()[:10]}\n- Previous approval: {previous}\n"
            f"- Merged features (they change only by a new feature): {', '.join(merged) or 'none'}\n"
            f"- Amendable features (not merged): {', '.join(open_ones) or 'none'}\n"
            f"- What: {what}\n- Why: {why}\n- Features changed: {changed}\n- Merged work: {covers}\n")


def cancel_texts(text):
    """Return the texts amendments.md may have held before its last block, as amend padded them, else None."""
    starts = [one.start() for one in re.finditer(r"^## A\d+:", text, re.MULTILINE)]
    head = text[:starts[-1]] if starts else None
    if head is None:
        return None
    return [head[:len(head) - cut] for cut in (0, 1, 2) if cut == 0 or head.endswith("\n" * cut)]


def cancel_findings(folder, approved, texts):
    """Return (the text to restore or None, what differs): the split against the pin once the last block is gone."""
    found = [one for one in check_backlog.approval_findings(folder) if not one.startswith(check_backlog.AMENDMENTS)]
    held = approved.get(check_backlog.AMENDMENTS)
    for text in texts:
        if (hashlib.sha256(text.encode("utf-8").replace(b"\r\n", b"\n")).hexdigest() == held) if held else not text:
            return text, found
    return None, found + [f"{check_backlog.AMENDMENTS} cannot be restored to what the pin approved "
                          f"({'absent from the files' if not held else 'its approved hash'} does not match)"]
