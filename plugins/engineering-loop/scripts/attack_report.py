"""What the pull request says of a round: proven first, then held, not proven, not run, and the not tried folded."""
import re

KEEP = re.compile(r"ATTACK-GOT-IN|Error|FAIL|fail", re.IGNORECASE)
OPEN_WORDS = ("not proven", "not run", "not tried")


def excerpt(output):
    """Return the few lines of a test run that show the attack getting in, the run's mark left out."""
    lines = [re.sub(r"(ATTACK-GOT-IN): *[0-9a-f]{16}", r"\1", line).strip()[:200]
             for line in output.splitlines() if KEEP.search(line)]
    return "\n".join(dict.fromkeys(lines[:6]))


def plain(line):
    """Return a suspicion as one line that cannot change the report around it."""
    return line.replace("<", "&lt;").replace("`", "'")


def rows(entries):
    """Return one line for each entry with its reason."""
    return [f"- {plain(entry['line'])} ({plain(entry['note'])})" for entry in entries]


def text(now):
    """Return the report of a round, in Markdown."""
    by = {status: [entry for entry in now["queue"] if entry["status"] == status]
          for status in ("proven", "closed", "held", *OPEN_WORDS)}
    found = by["proven"] + by["closed"]
    out = ["## Attack round", "",
           f"Gets in: {len(found)}. Tried, held: {len(by['held'])}. Not proven: {len(by['not proven'])}. "
           f"Not run: {len(by['not run'])}. Not tried: {len(by['not tried'])}."]
    if not now["queue"]:
        out.append("The reader suspected nothing. That does not say the change is safe.")
    for entry in found:
        state = "OPEN, not closed" if entry["status"] == "proven" else "closed, the same test now holds"
        out += [f"- **Gets in** ({state}): {plain(entry['line'])}", f"  - test: `{entry['test']}` (`{entry['note']}`)"]
        out += [f"  - output: `{plain(line)}`" for line in entry["output"].splitlines()]
    out += [f"- Tried, held: {plain(entry['line'])}" for entry in by["held"]]
    for status, title in (("not proven", "Not proven (no fault shown, not called safe)"),
                          ("not run", "Not run (a person runs these)")):
        if by[status]:
            out += ["", f"{title}:", *rows(by[status])]
    if by["not tried"]:
        out += ["", "<details>", f"<summary>Not tried: {len(by['not tried'])} (not checked, not called safe)</summary>",
                "", *rows(by["not tried"]), "", "</details>"]
    return "\n".join(out)
