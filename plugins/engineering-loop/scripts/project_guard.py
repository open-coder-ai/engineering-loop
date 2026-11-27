"""Layer 3 at merge: the driver runs the guard scan on an item's commits and records what it found."""
import os
import re

import check_backlog
from project_guard_run import clean, scan
from project_guard_text import HEADING, INTRO, code, expected, finding_text, lines, section_lines  # noqa: F401

MODES = ("report", "enforce", "off")
FIELD = r"(?:^\s*-\s*|·\s*){}:\s*([^·\n]*)"


def values(text, label):
    """Return the raw value of every `label:` segment of a preflight, without its comment."""
    return [found.group(1).split("<!--")[0].strip() for found in re.finditer(
        FIELD.format(re.escape(label)), text, re.MULTILINE)]


def read_settings(text):
    """Return (mode, required) from the `Guard scan:` and `Guard scan required:` lines; raise ValueError if wrong."""
    near = check_backlog.guard_scan_findings(text)
    if near:
        raise ValueError(near[0])
    modes, needed = values(text, "Guard scan"), values(text, "Guard scan required")
    mode = modes[0].strip("[]` ").lower() if modes else "report"
    answer = needed[0].strip("[]` ").lower() if needed else "no"
    if len(modes) > 1 or mode not in MODES:
        raise ValueError(f"preflight.md has 'Guard scan: {', '.join(modes)}', which is not one of: {', '.join(MODES)} "
                         "(one line; leave it out for report)")
    if len(needed) > 1 or answer not in ("yes", "no"):
        raise ValueError(f"preflight.md has 'Guard scan required: {', '.join(needed)}', which is not yes or no "
                         "(one line; leave it out for no)")
    if mode == "off" and answer == "yes":
        raise ValueError("preflight.md says 'Guard scan: off' and 'Guard scan required: yes', which cannot both hold")
    return mode, answer == "yes"


def refusal(record):
    """Return why the item must not merge, else None.

    A scan that did not run always parks in enforce, and in report when `Guard scan required` is yes; in enforce a
    blocker, or a file or submodule the scan did not read, parks too.
    """
    if record["outcome"] == "not_run":
        if record["mode"] == "enforce" or record["required"]:
            return f"guard scan did not run: {record['reason']}"
        return None
    if record["mode"] != "enforce" or record["outcome"] in ("skipped", "off"):
        return None
    named = [finding_text(item) for item in record["findings"]]
    named += [f"not scanned: {code(name)}" for name in record["not_scanned"] if record["unscanned_blocks"]]
    if not named:
        return None
    more = f" (and {len(named) - 3} more)" if len(named) > 3 else ""
    return f"guard scan (enforce) refuses the merge: {len(named)} blocking finding(s): {'; '.join(named[:3])}{more}"


BLOCK = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]*" + re.escape(HEADING) + r"[ \t#]*$", re.IGNORECASE)
RECORD_BLOCK = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]*Guard scan[ \t#]*$", re.IGNORECASE)
ANY_HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})(?:[ \t]|$)")


def split_blocks(text, pattern=BLOCK):
    """Return (the lines outside every block the heading pattern names, the lines of each), for any heading level."""
    outside, blocks, level = [], [], None
    for line in text.splitlines():
        found = pattern.match(line)
        heading = ANY_HEADING.match(line)
        if found:
            level = len(found.group(1))
            blocks.append([])
        elif level and heading and len(heading.group(1)) <= level:
            level = None
        if level and not found:
            blocks[-1].append(line)
        elif not level:
            outside.append(line)
    return outside, blocks


def summary_block(record):
    """Return the lines of the driver's block in an item's run summary: the intro, then the record's lines."""
    first, *rest = lines(record)
    return [INTRO, f"- {first}", *rest]


def read_text(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def write_summary(spec, record):
    """Remove every driver block from the item's run-summary.md, wherever it sits; write the one block at the end."""
    path = os.path.join(spec, "run-summary.md") if spec else ""
    text = read_text(path) if os.path.exists(path) else "# Run summary\n"
    if text is None or not spec:
        print("warning: the item's run-summary.md cannot be read; its guard scan result is in status.json only")
        return
    outside, _ = split_blocks(text)
    body = "\n".join(outside).rstrip("\n")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{body}\n\n## {HEADING}\n" + "\n".join(summary_block(record)) + "\n")


def summary_path(spec, entry):
    """Return the item's run-summary.md when it holds the driver's Guard scan block, else None."""
    path = os.path.join(spec, "run-summary.md") if spec else None
    return path if path and entry.get("guard_scan") and os.path.isfile(path) else None


SPEAKS = re.compile(r"guard\s*scan\s*:", re.IGNORECASE)


def forged(lines_):
    """Return the lines that speak for the guard scan: any line with the words `guard scan:` in it."""
    return [line.strip() for line in lines_ if SPEAKS.search(line)]


def record_problems(text, status):
    """Return what differs between the project record's Guard scan section and the lines status.json makes."""
    want = expected(status)
    outside, blocks = split_blocks(text, RECORD_BLOCK)
    body = [line.strip() for line in blocks[0] if line.strip()] if len(blocks) == 1 else None
    if (want and (body != want or forged(outside))) or (not want and (blocks or forged(outside))):
        return ["the Guard scan section is not the lines the driver wrote from status.json (status.json is the "
                "source of truth): copy it exactly, once, with no line added, changed or missing"]
    return []


def summary_problems(folder, status):
    """Return what differs between each scanned item's run-summary block and the lines status.json makes."""
    found = []
    for name, item in status["items"].items():
        if not (item.get("guard_scan") and item.get("spec")):
            continue
        text = read_text(os.path.join(folder, item["spec"], "run-summary.md"))
        outside, blocks = split_blocks(text or "")
        want = summary_block(item["guard_scan"])
        if text is None or len(blocks) != 1 or [line.strip() for line in blocks[0] if line.strip()] != want or forged(
                outside):
            found.append(f"{name}: its run-summary.md must hold the driver's one Guard scan block, as status.json "
                         "makes it, and no other line speaking for the guard scan")
    return found


def restore_summaries(folder, status):
    """Rewrite from status.json each scanned item's run-summary block that is missing or differs; return the paths."""
    fixed = []
    for name, item in status["items"].items():
        spec = os.path.join(folder, item["spec"]) if item.get("spec") else ""
        if item.get("guard_scan") and os.path.isdir(spec) and summary_problems(folder, {"items": {name: item}}):
            write_summary(spec, item["guard_scan"])
            fixed.append(os.path.join(spec, "run-summary.md"))
    return fixed


def at_merge(cfg, item, entry, tree, tip, commit, spec):
    """Scan the item's commits, record it under the item, say so; return why to park, or None.

    The run summary is written later, by end_item, so a resume after a crash finds the specs repo clean for the gate.
    """
    mode, required = cfg.get("guard_scan", "report"), cfg.get("guard_scan_required", False)
    record = {"mode": mode, "required": required, "range": f"{tip[:12]}..{commit[:12]}"}
    record.update({"outcome": "off", "reason": "preflight"} if mode == "off" else scan(tree, tip, commit))
    entry["guard_scan"] = record
    for line in lines(record):
        print(f"{'warning: ' if record['outcome'] in ('not_run', 'skipped') else ''}{item}: {line}")
    return refusal(record)
