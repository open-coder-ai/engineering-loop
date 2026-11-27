"""Layer 3 at merge: the driver runs the guardrail scan on an item's commit range and records what it found."""
import hashlib
import json
import os
import re
import subprocess
import sys

from guard_checks import report
from loop_md import section

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCAN = os.path.join(HERE, "guard_scan.py")
INDEX = os.path.join(PLUGIN, "guardrails", "packs.json")
MANIFEST = os.path.join(PLUGIN, ".claude-plugin", "plugin.json")
MODES = ("report", "enforce", "off")
LEGACY = ("repo", "agent", "none")  # the older `Guardrails:` line: where Chock policies are armed
SCAN_SECONDS = 120
FIELD = r"(?:^\s*-\s*|·\s*){}:\s*([^·\n]*)"
MARKER_RULE = "secrets/fixture-marker-used"
LIST_LIMIT = 50
TEXT_LIMIT = 300
HEADING = "Guardrails at merge (written by the driver)"
INTRO = ("The driver ran the guardrail scan on each item's commit range before it merged the item. The person who "
         "merges this pull request is the approval for every fixture marker listed here.")


def values(text, label):
    """Return the raw value of every `label:` segment of a preflight, without its comment."""
    return [found.group(1).split("<!--")[0].strip() for found in re.finditer(
        FIELD.format(re.escape(label)), text, re.MULTILINE)]


def read_settings(text):
    """Return (mode, required) from the preflight lines; raise ValueError naming a value that is not allowed."""
    modes = []
    for raw in values(text, "Guardrails"):
        word = raw.strip("[]` ").lower()
        if word in MODES:
            modes.append(word)
        elif not (re.match(r"[a-z]+", word) and re.match(r"[a-z]+", word).group() in LEGACY):
            raise ValueError(f"preflight.md has 'Guardrails: {raw}', which is not one of: {', '.join(MODES)} (or the "
                             "older repo, agent or none; leave the scan line out for report)")
    if len(modes) > 1:
        raise ValueError("preflight.md has more than one 'Guardrails: report | enforce | off' line")
    needed = values(text, "Guardrails required")
    answer = needed[0].strip("[]` ").lower() if needed else "no"
    if len(needed) > 1 or answer not in ("yes", "no"):
        raise ValueError(f"preflight.md has 'Guardrails required: {', '.join(needed)}', which is not yes or no "
                         "(leave the line out for no)")
    mode = modes[0] if modes else "report"
    if mode == "off" and answer == "yes":
        raise ValueError("preflight.md says 'Guardrails: off' and 'Guardrails required: yes', which cannot both hold")
    return mode, answer == "yes"


def legacy_value(text):
    """Return the first `Guardrails:` value that is not a scan mode (the older Chock line), or None."""
    return next((raw for raw in values(text, "Guardrails") if raw.strip("[]` ").lower() not in MODES), None)


def clean(text, limit=TEXT_LIMIT):
    """Return text with control characters escaped and its length cut, so a finding cannot reshape a record."""
    text = report.esc(text)
    return text if len(text) <= limit else text[:limit] + "..."


def environment():
    """Return the environment of the scan: the driver's own, without git variables that redirect it or Python's."""
    return {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "PYTHON"))}


def not_run(why):
    """Return the record of a scan that did not run, with the reason."""
    return {"outcome": "not_run", "reason": why}


def scan(tree, base, head):
    """Run the plugin's own scan on base..head in tree; return the record fields, or not_run with the reason."""
    try:
        with open(INDEX, "rb") as handle:
            raw = handle.read()
        index = json.loads(raw)["packs"]
        names = [pack["id"] for pack in index]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return not_run(f"the plugin's pack index cannot be read: {error}")
    if not os.path.isfile(SCAN):
        return not_run("guard_scan.py is missing from the plugin")
    digest = hashlib.sha256(raw).hexdigest()
    argv = [sys.executable, "-E", "-s", SCAN, "scan", "--repo", tree, "--base", base, "--head", head,
            "--packs", ",".join(names), "--format", "json", "--no-header", "--expect-index-sha256", digest]
    try:
        done = subprocess.run(argv, cwd=HERE, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=SCAN_SECONDS, env=environment(), check=False)
    except subprocess.TimeoutExpired:
        return not_run(f"the scan did not finish in {SCAN_SECONDS} seconds")
    except OSError as error:
        return not_run(f"the scan could not start: {error.strerror or error}")
    try:
        found = json.loads(done.stdout)
        if done.returncode in (0, 1) and found["guardrails"] == "ran":
            return fields(found, index, digest)
        why = clean(found.get("error") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        why = ""
    detail = f": {why}" if why else " with output the driver cannot read"
    return not_run(f"the scan exited {done.returncode}{detail}")


def fields(found, index, digest):
    """Return the record fields from the scan's JSON: packs, counts, error findings, markers, files not scanned."""
    results = found["results"]
    outcomes = [pack["outcome"] for pack in found["packs"]]
    outcome = next((word for word in ("error", "fail") if word in outcomes), "skipped" if all(
        word == "skipped" for word in outcomes) else "pass")
    where = [(item, item["locations"][0]["physicalLocation"]) for item in results]
    count = {level: sum(item["level"] == level for item in results) for level in ("error", "warning", "note")}
    try:
        with open(MANIFEST, encoding="utf-8") as handle:
            version = json.load(handle)["version"]
    except (OSError, ValueError, KeyError):
        version = "unknown"
    return {"outcome": outcome, "reason": None, "plugin_version": version, "index_sha256": digest,
            "packs": [{"id": pack["id"], "outcome": pack["outcome"]} for pack in found["packs"]], "counts": count,
            "findings": [{"rule_id": item["ruleId"], "file": spot["artifactLocation"]["uri"],
                          "line": spot["region"]["startLine"], "message": item["message"]["text"]}
                         for item, spot in where if item["level"] == "error"][:LIST_LIMIT],
            "fixture_markers": [{"file": spot["artifactLocation"]["uri"], "line": spot["region"]["startLine"]}
                                for item, spot in where if item["ruleId"] == MARKER_RULE][:LIST_LIMIT],
            "not_scanned": [str(name) for name in found["unscanned"]][:LIST_LIMIT],
            "unscanned_blocks": any(pack.get("unscanned", "fail") == "fail" for pack in index)}


def refusal(record):
    """Return why the item must not merge (a blocker in enforce mode, or a scan required and not run), else None."""
    if record["outcome"] == "not_run":
        return f"guardrails required but not run: {record['reason']}" if record["required"] else None
    if record["mode"] != "enforce":
        return None
    named = [finding_text(item) for item in record["findings"]]
    named += [f"not scanned: {clean(name)}" for name in record["not_scanned"] if record["unscanned_blocks"]]
    if not named:
        return None
    more = f" (and {len(named) - 3} more)" if len(named) > 3 else ""
    return f"guardrails (enforce) refuse the merge: {len(named)} blocking finding(s): {'; '.join(named[:3])}{more}"


def finding_text(item):
    """Return a finding as one escaped line: rule, place, message."""
    return clean(f"[{item['rule_id']}] {item['file']}:{item['line']}: {item['message']}")


def lines(record):
    """Return a record as lines: the summary first, then one `- ` line per finding, marker and file not scanned."""
    if record["outcome"] == "off":
        return ["guardrails: off (preflight)"]
    if record["outcome"] == "not_run":
        went = "the item is parked" if record["required"] else "the item went on without the scan"
        return [f"guardrails: not run ({clean(record['reason'])}); mode {record['mode']}, required "
                f"{'yes' if record['required'] else 'no'}: {went}"]
    count, packs = record["counts"], ", ".join(f"{pack['id']} {pack['outcome']}" for pack in record["packs"])
    out = [f"guardrails: {record['mode']}, {record['outcome']}; packs {packs}; plugin {record['plugin_version']}; "
           f"index sha256 {record['index_sha256'][:12]}; findings {count['error']} error, {count['warning']} warning, "
           f"{count['note']} note; files not scanned {len(record['not_scanned'])}"]
    label = "blocking" if record["mode"] == "enforce" else "would block in enforce mode"
    out += [f"- {label}: {finding_text(item)}" for item in record["findings"]]
    out += [f"- fixture marker used: {clean(item['file'])}:{item['line']} (the merge is its approval)"
            for item in record["fixture_markers"]]
    return out + [f"- not scanned: {clean(name)}" for name in record["not_scanned"]]


def section_lines(status):
    """Return the `## Guardrails` section for status.md and the project record; nothing when no item was scanned."""
    items = [(name, item["guardrails"]) for name, item in status["items"].items() if item.get("guardrails")]
    if not items:
        return []
    out = ["", "## Guardrails", INTRO]
    for name, record in items:
        first, *rest = lines(record)
        out += [f"- {name}: {first}", *(f"  {line}" for line in rest)]
    return out


def record_problems(text, status):
    """Return the problem when the record's Guardrails section lacks a line the driver wrote from status.json."""
    wanted = [line.strip() for line in section_lines(status)[2:]]
    got = {line.strip() for line in section(text, "Guardrails")}
    if wanted and not all(line in got for line in wanted):
        return ["the Guardrails section differs from status.json: it must carry the driver's lines as written"]
    return []


def summary_path(spec, entry):
    """Return the item's run-summary.md when the driver put a Guardrails block in it, else None."""
    path = os.path.join(spec, "run-summary.md") if spec else None
    return path if path and entry.get("guardrails") and os.path.isfile(path) else None


def write_summary(spec, record):
    """Replace the driver's Guardrails block at the end of the item's run-summary.md; say so when there is none."""
    path = os.path.join(spec, "run-summary.md") if spec else ""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.split(f"\n## {HEADING}")[0].rstrip("\n")
        block = "\n".join(f"- {line}" if not line.startswith("- ") else line for line in lines(record))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"{text}\n\n## {HEADING}\n{INTRO}\n{block}\n")
    except OSError:
        print("warning: the item has no readable run-summary.md; its guardrail result is in status.json only")


def at_merge(cfg, item, entry, tree, tip, commit, spec):
    """Scan the item's range, record it under the item and in its run summary, say so; return why to park, or None."""
    mode, required = cfg.get("guardrails", "report"), cfg.get("guardrails_required", False)
    record = {"mode": mode, "required": required, "range": f"{tip[:12]}..{commit[:12]}"}
    record.update({"outcome": "off", "reason": "preflight"} if mode == "off" else scan(tree, tip, commit))
    entry["guardrails"] = record
    write_summary(spec, record)
    for line in lines(record):
        print(f"{'warning: ' if record['outcome'] == 'not_run' else ''}{item}: {line}")
    return refusal(record)
