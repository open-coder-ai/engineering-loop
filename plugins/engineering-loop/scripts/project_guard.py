"""Layer 3 at merge: the driver runs the guard scan on an item's commits and records what it found."""
import json
import os
import re

import check_backlog
import hidden_text
import loop_paths
from loop_md import write_atomic
from project_guard_run import INDEX, clean, scan
from project_guard_text import (HEADING, INTRO, NO_PACKS, code, expected, finding_text,  # noqa: F401
                                intro, lines, section_lines)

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
    if answer == "yes" and read_packs(text) == []:
        raise ValueError("preflight.md says 'Guard scan required: yes' and 'Packs: none': a required scan with no "
                         "packs chosen cannot hold (leave required out, or choose a pack)")
    return mode, answer == "yes"


LOOSE_PACKS = re.compile(r"(?:^[ \t]*[-*]?[ \t]*|\u00b7[ \t]*)(packs[ \t]*:)", re.IGNORECASE | re.MULTILINE)
EXACT_PACKS = re.compile(r"(?:^[ \t]*-[ \t]*|\u00b7[ \t]*)Packs:", re.MULTILINE)


def near_misses(text):
    """Return each spelling of a `Packs:` label at the start of a line or after a dot that is not the exact segment."""
    exact = {found.end() - len("Packs:") for found in EXACT_PACKS.finditer(text)}
    lines = text.splitlines()
    return [lines[text.count("\n", 0, found.start(1))].strip()[:80] for found in LOOSE_PACKS.finditer(text)
            if found.start(1) not in exact]


def read_packs(text):
    """Return the packs a preflight's `Packs:` segment chose: None when absent (every pack), [] for none, else ids.

    The segment sits on the `Guardrails:` line. Raise ValueError for a repeat, an empty value or an id not in the index.
    """
    found = values(text, "Packs")
    spelled = near_misses(text)
    if spelled:
        raise ValueError(f"preflight.md has '{spelled[0]}', which looks like the 'Packs:' segment but is not written "
                         "as '· Packs: id, id' or '· Packs: none' (exact spelling and case, on the Guardrails line); "
                         "it would be read as absent and every pack would run")
    if not found:
        return None
    if len(found) > 1:
        raise ValueError("preflight.md has more than one 'Packs:' segment (leave it out for every pack)")
    value = found[0].strip("[]` ")
    if value.lower() == "none":
        return []
    chosen = [name.strip("[]` ") for name in value.split(",")]
    if len(chosen) > 1 and any(name.lower() == "none" for name in chosen):
        raise ValueError(f"preflight.md has 'Packs: {value}': none cannot be combined with pack ids")
    try:
        with open(INDEX, encoding="utf-8") as handle:
            known = [pack["id"] for pack in json.load(handle)["packs"]]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"preflight.md has 'Packs:' but the plugin's pack index cannot be read: {error}")
    bad = [name or "(empty)" for name in chosen if name not in known]
    if bad:
        raise ValueError(f"preflight.md has 'Packs: {value}': not in the pack index: {', '.join(bad)} "
                         f"(known: {', '.join(known)}; or none)")
    return list(dict.fromkeys(chosen))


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
    return [intro([record]), f"- {first}", *rest]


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
    write_atomic(path, f"{body}\n\n## {HEADING}\n" + "\n".join(summary_block(record)) + "\n")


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
    outside, blocks = split_blocks(hidden_text.mask(text), RECORD_BLOCK)  # a section in a comment or fence is unseen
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
        outside, blocks = split_blocks(hidden_text.mask(text or ""))  # a block in a comment or a fence is unseen
        want = summary_block(item["guard_scan"])
        if text is None or len(blocks) != 1 or [line.rstrip() for line in blocks[0] if line.strip()] != want or forged(
                outside):
            found.append(f"{name}: its run-summary.md must hold the driver's one Guard scan block, as status.json "
                         "makes it, unindented, and no other line speaking for the guard scan")
        hides = hidden_text.hiding(text or "", block=False)
        if hides:
            found.append(f"{name}: its run-summary.md holds {' and '.join(hides)}, which GitHub does not show as "
                         "written and can hide the driver's Guard scan block; write it as plain Markdown")
    return found


def committed_outside(specs, path):
    """Return the lines outside the driver's blocks in the file as committed at HEAD, or None when it is not there."""
    done = loop_paths.run_in(specs, ["show", f"HEAD:{os.path.relpath(path, specs).replace(os.sep, '/')}"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return "\n".join(split_blocks(done.stdout)[0]).rstrip("\n") if done.returncode == 0 else None


def restore_summaries(folder, specs, status):
    """Rewrite from status.json each scanned item's run-summary block that is missing or differs.

    Return (the files that may be committed, one line per thing to say). A file may be committed only when the block
    is now right and the only change from what the specs repo holds is the block; an unreadable file is left alone.
    """
    commit, notes = [], []
    for name, item in status["items"].items():
        spec = os.path.join(folder, item["spec"]) if item.get("spec") else ""
        path = os.path.join(spec, "run-summary.md")
        if not (item.get("guard_scan") and os.path.isdir(spec)):
            continue
        if not summary_problems(folder, {"items": {name: item}}):
            continue
        existed = os.path.exists(path)
        if existed and read_text(path) is None:
            notes.append(f"resume: {path} cannot be read as UTF-8, so nothing was rewritten; a person must fix it")
            continue
        before = committed_outside(specs, path)
        write_summary(spec, item["guard_scan"])
        outside, _ = split_blocks(read_text(path))
        speaking = [number for number, line in enumerate(read_text(path).splitlines(), 1)
                    if SPEAKS.search(line) and line in outside]
        if speaking:
            notes.append(f"resume: {path}:{speaking[0]}: a line speaks for the guard scan outside the driver's block; "
                         "the block was rewritten, the line is left for a person to remove, nothing was committed")
        elif existed and before is None:
            notes.append(f"resume: {path} is not in the specs repo and not the driver's; its block was rewritten and "
                         "the file left uncommitted")
        elif existed and before != "\n".join(outside).rstrip("\n"):
            notes.append(f"resume: {path} differs from the committed file outside the driver's block; its block was "
                         "rewritten and the file left uncommitted")
        else:
            commit.append(path)
    return commit, notes


def at_merge(cfg, item, entry, tree, tip, commit, spec, delivered=False):
    """Scan the item's commits, record it under the item, say so; return why to park, or None.

    An empty range is a scan that did not run, unless delivered: the driver itself already delivered this commit.

    The run summary is written later, by end_item, so a resume after a crash finds the specs repo clean for the gate.
    """
    mode, required = cfg.get("guard_scan", "report"), cfg.get("guard_scan_required", False)
    record = {"mode": mode, "required": required, "range": f"{tip[:12]}..{commit[:12]}"}
    packs = cfg.get("guard_packs")
    if mode == "off":
        found = {"outcome": "off", "reason": "preflight"}
    elif packs == []:
        found = {"outcome": "off", "reason": NO_PACKS}
    else:
        found = scan(tree, tip, commit, mode) if packs is None else scan(tree, tip, commit, mode, packs)
    if found.get("outcome") == "skipped" and found.get("commits") == 0 and not delivered:  # a claimed tip adds commits
        found = {"outcome": "not_run", "reason": f"the item's range {tip[:12]}..{commit[:12]} holds no commits, so "
                                                 "nothing was scanned"}
    record.update(found)
    entry["guard_scan"] = record
    for line in lines(record):
        print(f"{'warning: ' if record['outcome'] in ('not_run', 'skipped') else ''}{item}: {line}")
    return refusal(record)
