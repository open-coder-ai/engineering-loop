"""Layer 3 at merge: the driver runs the guard scan on an item's commits and records what it found."""
import os
import re

from loop_md import section
from project_guard_run import clean, scan

MODES = ("report", "enforce", "off")
FIELD = r"(?:^\s*-\s*|·\s*){}:\s*([^·\n]*)"
HEADING = "Guard scan at merge (written by the driver)"
INTRO = ("The driver ran the guard scan on every commit of each item before it merged the item. The person who "
         "merges this pull request is the approval for every fixture marker listed here.")


def values(text, label):
    """Return the raw value of every `label:` segment of a preflight, without its comment."""
    return [found.group(1).split("<!--")[0].strip() for found in re.finditer(
        FIELD.format(re.escape(label)), text, re.MULTILINE)]


def read_settings(text):
    """Return (mode, required) from the `Guard scan:` and `Guard scan required:` lines; raise ValueError if wrong."""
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
    """Return why the item must not merge (a blocker in enforce mode, or a scan required and not run), else None."""
    if record["outcome"] == "not_run":
        return f"guard scan required but not run: {record['reason']}" if record["required"] else None
    if record["mode"] != "enforce":
        return None
    named = [finding_text(item) for item in record["findings"]]
    named += [f"not scanned: {clean(name)}" for name in record["not_scanned"] if record["unscanned_blocks"]]
    if not named:
        return None
    more = f" (and {len(named) - 3} more)" if len(named) > 3 else ""
    return f"guard scan (enforce) refuses the merge: {len(named)} blocking finding(s): {'; '.join(named[:3])}{more}"


def finding_text(item):
    """Return a finding as one escaped line: rule, place, the commit that added it, message."""
    commit = f" (commit {item['commit']})" if item.get("commit") else ""
    return clean(f"[{item['rule_id']}] {item['file']}:{item['line']}{commit}: {item['message']}")


def lines(record):
    """Return a record as lines: the summary first, then one `- ` line per finding, marker and file not scanned."""
    if record["outcome"] == "off":
        return ["guard scan: off (preflight)"]
    if record["outcome"] == "not_run":
        went = "the item is parked" if record["required"] else "the item went on without the scan"
        return [f"guard scan: not run ({clean(record['reason'])}); mode {record['mode']}, required "
                f"{'yes' if record['required'] else 'no'}: {went}"]
    count, packs = record["counts"], ", ".join(f"{pack['id']} {pack['outcome']}" for pack in record["packs"])
    out = [f"guard scan: {record['mode']}, {record['outcome']}; packs {packs}; commits scanned {record['commits']}; "
           f"plugin {record['plugin_version']}; index sha256 {record['index_sha256'][:12]}; findings "
           f"{count['error']} error, {count['warning']} warning, {count['note']} note; "
           f"files not scanned {len(record['not_scanned'])}"]
    label = "blocking" if record["mode"] == "enforce" else "would block in enforce mode"
    out += [f"- {label}: {finding_text(item)}" for item in record["findings"]]
    out += [f"- fixture marker used: {clean(item['file'])}:{item['line']}"
            + (f" (commit {item['commit']})" if item.get("commit") else "") + " (the merge is its approval)"
            for item in record["fixture_markers"]]
    return out + [f"- not scanned: {clean(name)}" for name in record["not_scanned"]]


def section_lines(status):
    """Return the `## Guard scan` section for status.md and the project record; nothing when no item was scanned."""
    items = [(name, item["guard_scan"]) for name, item in status["items"].items() if item.get("guard_scan")]
    if not items:
        return []
    out = ["", "## Guard scan", INTRO]
    for name, record in items:
        first, *rest = lines(record)
        out += [f"- {name}: {first}", *(f"  {line}" for line in rest)]
    return out


def record_problems(text, status):
    """Return the problem when the record's Guard scan section lacks a line the driver wrote from status.json."""
    wanted = [line.strip() for line in section_lines(status)[2:]]
    got = {line.strip() for line in section(text, "Guard scan")}
    if wanted and not all(line in got for line in wanted):
        return ["the Guard scan section differs from status.json: it must carry the driver's lines as written"]
    return []


def summary_path(spec, entry):
    """Return the item's run-summary.md when the driver put a Guard scan block in it, else None."""
    path = os.path.join(spec, "run-summary.md") if spec else None
    return path if path and entry.get("guard_scan") and os.path.isfile(path) else None


def write_summary(spec, record):
    """Replace the driver's Guard scan block at the end of the item's run-summary.md; say so when there is none."""
    path = os.path.join(spec, "run-summary.md") if spec else ""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().split(f"\n## {HEADING}")[0].rstrip("\n")
        block = "\n".join(line if line.startswith("- ") else f"- {line}" for line in lines(record))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"{text}\n\n## {HEADING}\n{INTRO}\n{block}\n")
    except OSError:
        print("warning: the item has no readable run-summary.md; its guard scan result is in status.json only")


def at_merge(cfg, item, entry, tree, tip, commit, spec):
    """Scan the item's commits, record it under the item and in its run summary, say so; return why to park, or None."""
    mode, required = cfg.get("guard_scan", "report"), cfg.get("guard_scan_required", False)
    record = {"mode": mode, "required": required, "range": f"{tip[:12]}..{commit[:12]}"}
    record.update({"outcome": "off", "reason": "preflight"} if mode == "off" else scan(tree, tip, commit))
    entry["guard_scan"] = record
    write_summary(spec, record)
    for line in lines(record):
        print(f"{'warning: ' if record['outcome'] == 'not_run' else ''}{item}: {line}")
    return refusal(record)
