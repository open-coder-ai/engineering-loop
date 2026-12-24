"""What the pull request says of a round: the proven first, then the held, then the not tried, folded."""
import re

KEEP = re.compile(r"ATTACK-GOT-IN|Error|FAIL|fail", re.IGNORECASE)


def excerpt(output):
    """Return the few lines of a test run that show the attack getting in, the run's mark left out."""
    lines = [re.sub(r"(ATTACK-GOT-IN): *[0-9a-f]{16}", r"\1", line).strip()[:200]
             for line in output.splitlines() if KEEP.search(line)]
    return "\n".join(dict.fromkeys(lines[:6]))


def plain(line):
    """Return a suspicion as one line that cannot change the report around it."""
    return line.replace("<", "&lt;").replace("`", "'")


def text(now):
    """Return the report of a round, in Markdown."""
    by = {status: [entry for entry in now["queue"] if entry["status"] == status]
          for status in ("proven", "closed", "held", "not tried")}
    out = ["## Attack round"]
    if not now["queue"]:
        out.append("The reader suspected nothing. That does not say the change is safe.")
    for entry in by["proven"] + by["closed"]:
        state = "OPEN, not closed" if entry["status"] == "proven" else "closed, the same test now holds"
        out += [f"- **Gets in** ({state}): {plain(entry['line'])}", f"  - test: `{entry['test']}` (`{entry['note']}`)"]
        out += [f"  - output: `{plain(line)}`" for line in entry["output"].splitlines()]
    out += [f"- Tried, held: {plain(entry['line'])}" for entry in by["held"]]
    unread = now["unread"]
    if by["not tried"] or unread:
        out += ["", "<details>", f"<summary>Not tried: {len(by['not tried'])} (not checked, not called safe)"
                f"{f'; reader lines not read: {len(unread)}' if unread else ''}</summary>", ""]
        out += [f"- {plain(entry['line'])} ({plain(entry['note'])})" for entry in by["not tried"]]
        out += [f"- not read: {plain(line[:200])}" for line in unread]
        out += ["", "</details>"]
    return "\n".join(out)
