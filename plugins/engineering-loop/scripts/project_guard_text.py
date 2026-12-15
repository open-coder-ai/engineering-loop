"""The guard scan's words for status.md, the run summary and the project record: one source, escaped as code."""
import re

from project_guard_run import LIST_LIMIT, clean

HEADING = "Guard scan at merge (written by the driver)"
ALL_SCANNED = ("The driver ran the guard scan on every commit of each item, with the packs each row lists, before "
               "it merged the item.")
SOURCE = ("status.json is the hash-protected source of truth: this section and each item's run-summary block must "
          "equal the lines the driver writes from it, and the person who merges this pull request reads them. Findings "
          "and file names are shown as code, with ` < > [ ] written as \\x escapes.")
INTRO = f"{ALL_SCANNED} {SOURCE}"
BRIEF = "What was scanned and where the truth is kept is stated once, in the project record (project-verify.md)."
NO_PACKS = "no packs chosen"  # the reason of an `off` record whose preflight says `Packs: none`
SCANNED = ("pass", "fail")  # the outcomes of a scan that ran on every commit of the item
ESCAPES = {"`": "\\x60", "<": "\\x3c", ">": "\\x3e", "[": "\\x5b", "]": "\\x5d"}


def code(text):
    """Return text as an inline code span: control characters and ` < > [ ] escaped, the length cut."""
    return "`" + "".join(ESCAPES.get(char, char) for char in clean(text)) + "`"


def rule_of(item):
    """Return a rule id with nothing but letters, digits, / _ and -, so it needs no escaping."""
    return re.sub(r"[^A-Za-z0-9/_-]", "?", str(item["rule_id"]))[:80]


def place_text(item):
    """Return a finding's or a marker's file and line as code, and the commit that added it."""
    commit = f" (commit {re.sub('[^0-9a-f]', '?', str(item['commit']))[:40]})" if item.get("commit") else ""
    return code(f"{item['file']}:{item['line']}") + commit


def finding_text(item):
    """Return a finding as one line: the rule, the file and line as code, the commit that added it, the message."""
    return f"[{rule_of(item)}] {place_text(item)}: {code(item['message'])}"


def intro(records):
    """Return the section's first paragraph, its claim about what was scanned taken from the records' outcomes."""
    scanned = sum(record["outcome"] in SCANNED for record in records)
    if scanned == len(records):
        return INTRO
    return (f"This is the driver's guard scan record of each item: the scan ran on every commit of {scanned} of the "
            f"{len(records)} item(s) here before the merge, with the packs each row lists; for the others it did not "
            f"(off, not run or skipped), as their rows say. {SOURCE}")


def listed(rows, what):
    """Return the first LIST_LIMIT rows, then one line saying how many more the record holds, when it holds more."""
    more = len(rows) - LIST_LIMIT
    return rows[:LIST_LIMIT] + ([f"- {more} more {what} not listed here; status.json holds every one"]
                                if more > 0 else [])


def lines(record):
    """Return a record as lines: the summary first, then one `- ` line per finding, marker and file not scanned."""
    if record["outcome"] == "off" and record.get("reason") == NO_PACKS:
        return [f"guardrails: {NO_PACKS} (preflight says Packs: none); no scan ran"]
    if record["outcome"] == "off":
        return ["guard scan: off (preflight)"]
    if record["outcome"] in ("not_run", "skipped"):
        word = "not run" if record["outcome"] == "not_run" else "skipped"
        parked = record["mode"] == "enforce" or (record["required"] and record["outcome"] == "not_run")
        went = "the item is parked" if parked else "the item went on without the scan"
        return [f"guard scan: {word} ({clean(record['reason'])}); mode {record['mode']}, required "
                f"{'yes' if record['required'] else 'no'}: {went if record['outcome'] == 'not_run' else 'no scan ran'}"]
    count, packs = record["counts"], ", ".join(f"{pack['id']} {pack['outcome']}" for pack in record["packs"])
    out = [f"guard scan: {record['mode']}, {record['outcome']}; packs {packs}; commits scanned {record['commits']}; "
           f"plugin {record['plugin_version']}; index sha256 {record['index_sha256'][:12]}; data sha256 "
           f"{record['data_sha256'][:12]}; findings {count['error']} error, {count['warning']} warning, "
           f"{count['note']} note; files not scanned {len(record['not_scanned'])}"]
    label = "blocking" if record["mode"] == "enforce" else "would block in enforce mode"
    out += listed([f"- {label}: {finding_text(item)}" for item in record["findings"]], "error finding(s)")
    out += listed([f"- fixture marker used: {marker_text(item)}" for item in record["fixture_markers"]],
                  "fixture marker(s), each in the merge's approval list,")
    return out + listed([f"- not scanned: {code(name)}" for name in record["not_scanned"]], "file(s) not scanned")


def marker_text(item):
    """Return a fixture marker's place as code, the commit that added it, and who approves it."""
    return f"{place_text(item)} (the merge is its approval)"


def section_lines(status, brief=False):
    """Return the `## Guard scan` section for status.md and the project record; nothing when no item was scanned.

    The approval list at the end names every fixture marker, however many there are: the merge approves each one.
    brief (status.md) leaves out the claim, which the project record holds once, and the list when no marker was used.
    """
    items = [(name, item["guard_scan"]) for name, item in status["items"].items() if item.get("guard_scan")]
    if not items:
        return []
    out = ["", "## Guard scan", BRIEF if brief else intro([record for _, record in items])]
    for name, record in items:
        first, *rest = lines(record)
        out += [f"- {name}: {first}", *(f"  {line}" for line in rest)]
    marks = [f"- {name}: {marker_text(item)}" for name, record in items
             for item in record.get("fixture_markers") or []]
    if brief and not marks:
        return out
    return out + ["", "### Fixture markers used (approved by the merge of this pull request)", *(marks or ["- none"])]


def expected(status):
    """Return the lines a record's Guard scan section must hold, in order: the section's non-blank lines."""
    return [line.strip() for line in section_lines(status)[2:] if line.strip()]
