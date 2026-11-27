"""Print the scan: the loop's findings text (control characters escaped) and the SARIF-worded JSON."""
import hashlib
import json
import sys
import unicodedata

from guard_checks.base import data

LEVELS = {"blocker": "error", "warning": "warning", "minor": "note"}
NOT_RUN = "guardrails: not run"


def esc(text):
    """Return text with every control, format, line-separator and lone-surrogate character written as an escape."""
    out = []
    for char in str(text):
        if unicodedata.category(char) in ("Cc", "Cs", "Cf", "Zl", "Zp"):
            out.append(f"\\x{ord(char):02x}" if ord(char) <= 0xFF else f"\\u{ord(char):04x}")
        else:
            out.append(char)
    return "".join(out)


def level_of(item):
    """Return a finding's SARIF level: error for a blocker, warning, note for a minor one."""
    return LEVELS[item.severity]


def label_of(pack, item):
    """Return blocking only for an error in an enforce-mode pack; in report mode nothing is refused, so non-blocking."""
    return "blocking" if pack["mode"] == "enforce" and level_of(item) == "error" else "non-blocking"


def row(pack, item):
    """Return a finding as one row of the loop's findings format; a report-mode error says it would block."""
    where = f"{item.file}:{item.line}" if item.line else item.file
    would = "would block in enforce mode: " if pack["mode"] == "report" and level_of(item) == "error" else ""
    return esc(f"{label_of(pack, item)}: [{item.check}] {where}: {would}{item.message}")


def fingerprint(item, salt):
    """Return 16 hex of sha256(salt, the finding's line): equal lines match within a run; the line is not shown."""
    return hashlib.sha256(f"{salt}\0{item.key or item.message}".encode("utf-8", "surrogateescape")).hexdigest()[:16]


def result(pack, item, salt):
    """Return a SARIF result: ruleId, level, message.text, physicalLocation (uri, startLine from 1), a fingerprint."""
    out = {"pack": pack["id"], "ruleId": item.check, "level": level_of(item), "message": {"text": item.message},
           "locations": [{"physicalLocation": {"artifactLocation": {"uri": item.file},
                                               "region": {"startLine": max(item.line, 1)}}}],
           "partialFingerprints": {"primaryLocationLineHash": fingerprint(item, salt)}}
    cwe = data("checks.json").get(item.check, {}).get("cwe")
    return {**out, "cwe": cwe} if cwe else out


def print_text(results, files, index, header, skipped, not_scanned):
    """Print the findings text: the header (index, files not scanned), a row per finding, the count line."""
    if header:
        print(esc(f"index: {index['path']} sha256:{index['sha256']}"))
        print(f"not scanned: {not_scanned}")
    rows = [(label_of(pack, item), row(pack, item)) for pack, items, _, _ in results for item in items]
    for _, text in rows:
        print(text)
    if not rows:
        print(esc(f"none: {files} changed files scanned with {', '.join(p['id'] for p, *_ in results)}, "
                  "nothing new found"))
    blocking = sum(label == "blocking" for label, _ in rows)
    print(f"findings: {blocking} blocking, {len(rows) - blocking} non-blocking")
    print(esc(f"guard_scan: {', '.join(p['id'] + '=' + p['mode'] + '/' + o for p, _, o, _ in results)}; "
              f"{dict(skipped)}"), file=sys.stderr)


def print_json(results, files, index, skipped, code, not_scanned, salt):
    """Print the scan as JSON: packs with outcomes, SARIF-worded results, counts, the index path and its sha256."""
    items = [(pack, item) for pack, found, _, _ in results for item in found]
    print(json.dumps({
        "guardrails": "not run" if code == 2 else "ran", "index": index,
        "packs": [{"id": pack["id"], "mode": pack["mode"], "outcome": outcome, **({"error": why} if why else {})}
                  for pack, _, outcome, why in results],
        "files": files, "skipped": dict(skipped), "not_scanned": not_scanned,
        "unscanned": [item.file for _, item in items if item.check == "scan/file-not-scanned"],
        "results": [result(pack, item, salt) for pack, item in items],
        "blockers": sum(level_of(item) == "error" for _, item in items), "exit": code}, indent=2))
