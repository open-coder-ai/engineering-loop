"""The facts a project record lists: the tool configs and the packages the commits changed."""
import contextlib
import io
import json
import re

import check_dependencies
import check_sizing
import check_tool_configs


def tool_configs_changed(repo, base, head):
    """Return [{file, what}] for each tool config setting the commits base..head changed, as status.json keeps it."""
    tools = check_tool_configs
    try:
        names, sections, skipped = tools.load_configs(tools.CONFIGS_FILE)
        found, unread, _ = tools.check(repo, base, head, tools.changes(repo, base, head), [], names, sections, skipped)
    except (tools.CannotCheck, tools.NotChecked, SystemExit) as error:  # a fact line never stops a delivery
        return [{"file": "tool configs", "what": f"could not be read: {error}"}]
    return [{"file": path, "what": what} for path, what in found] + [
        {"file": "tool configs", "what": f"could not be read: {reason}"} for reason in unread]


SECTION_NOTE = re.compile(r"(?:section (\S+) not read|(\S+) \((?:not a dependency \w+|non-string "
                          r"dependency)\)|(\S+) entry .*|(project) table)$")
CONTEXT_NOTES = {"project.optional-dependencies", "dependency-groups", "build-system"}


def walk(node, label):
    """Return every value the dotted label reaches under a TOML table; a key may hold dots, so there may be several."""
    if not label:
        return [node]
    parts, found = label.split("."), []
    for count in range(1, len(parts) + 1):
        key = ".".join(parts[:count])
        if isinstance(node, dict) and key in node:
            found += walk(node[key], ".".join(parts[count:]))
    return found


REQUIREMENT_NOTES = ("included requirements ", "package source option ", "local requirement ", "requirement line ")


def go_directive_lines(text, word):
    """Return the sorted go.mod lines of one directive, whether it is written on one line or in a block."""
    found, block = [], None
    for raw in text.splitlines():
        line = check_dependencies.go_mod_code(raw)
        if not line:
            continue
        if block:
            if line == ")":
                block = None
            elif block == word:
                found.append(line)
            continue
        match = re.match(r"^([A-Za-z][\w.-]*)\b(.*)$", line)
        if match and match.group(2).strip() == "(":
            block = match.group(1)
        elif match and match.group(1) == word:
            found.append(line)
    return sorted(found)


def requirement_lines(text, start):
    """Return the sorted requirements lines that begin with start (a note holds a line cut at 80 characters)."""
    lines = (check_dependencies.without_comment(line) for line in check_dependencies.logical_lines(text))
    return sorted({line for line in lines if line.startswith(start)})


def leaves(node, prefix=""):
    """Return {dotted key: value} for the scalar and list values of a TOML table."""
    found = {}
    for key, value in node.items():
        if isinstance(value, dict):
            found.update(leaves(value, f"{prefix}{key}."))
        else:
            found[f"{prefix}{key}"] = value
    return found


def one_change(before, after):
    """Return 'key: old -> new' when two TOML tables differ in exactly one key, else ''."""
    if not (isinstance(before, dict) and isinstance(after, dict)):
        return ""
    old, new = leaves(before), leaves(after)
    keys = [key for key in sorted(set(old) | set(new)) if old.get(key) != new.get(key)]
    if len(keys) != 1:
        return ""
    key = keys[0]
    values = [check_dependencies.shown(json.dumps(table[key]), 60) if key in table else "(none)"
              for table in (old, new)]
    return f"{check_dependencies.shown(key, 40)}: {values[0]} -> {values[1]}"


def note_detail(repo, base, head, path, text, old_notes, old_path):
    """Return None for an unread-part note the range did not add or change, else what changed ('' when unknown)."""
    if text == "not a supported format" and check_dependencies.is_lockfile(path):
        return None  # a lockfile pins versions; the manifest next to it names the packages
    kind = check_dependencies.manifest_kind(path)
    if f"{old_path}: {text}" not in old_notes or kind not in ("requirements", "pyproject.toml", "cargo.toml", "go.mod"):
        return ""
    if kind == "pyproject.toml" and text.startswith("package source option "):
        return None  # the note holds the whole value, so the same note at the base is the same setting
    try:
        pair = check_dependencies.read_manifest_pair(repo, base, head, path, old_path if old_path != path else None)
        old, new = (check_dependencies.text_of(data, path) for data in pair)
        if kind == "requirements":
            body = next(text[len(prefix):] for prefix in REQUIREMENT_NOTES if text.startswith(prefix))
            before, after = requirement_lines(old, body), requirement_lines(new, body)
            return "" if not before or before != after else None
        if kind == "go.mod":
            word = re.fullmatch(r"section (\S+) directive not read", text).group(1)
            before, after = go_directive_lines(old, word), go_directive_lines(new, word)
            return "" if not before or before != after else None
        label = text if text in CONTEXT_NOTES else None
        match = SECTION_NOTE.match(text)
        label = label or next(value for value in match.groups() if value)
        before, after = (walk(check_dependencies.parse_toml(value), label) for value in (old, new))
    except Exception:  # noqa: BLE001 - not sure: list it
        return ""
    if len(before) != 1 or len(after) != 1:
        return ""
    return one_change(before[0], after[0]) if before != after else None


def stop_reason(error, printed):
    """Return one short line saying why the fact call stopped: what a stop printed, else the error's own text."""
    if isinstance(error, SystemExit):
        lines = [line for line in printed.splitlines() if line.strip()]
        text = lines[-1].strip().removeprefix("error: ") if lines else f"stopped (exit {error.code})"
    else:
        text = " ".join(str(error).split()) or type(error).__name__
    return text[:200]


MAX_PACKAGE_ROWS = 200


def package_row(note):
    """Return the row for a note, labelled for what it says: a part not read, a source named, or a move not compared."""
    if re.search(r"is added from|now comes from|source of .* changed", note):
        return {"file": "added packages", "what": f"source noted: {note}"}
    if re.search(r" moved into | is now bundled$", note):
        return {"file": "added packages", "what": f"section noted: {note}"}
    if "moved manifest not compared" in note:
        return {"file": "added packages", "what": f"not compared: {note}"}
    return {"file": "added packages", "what": f"not read: {note}"}


def packages_added(repo, base, head):
    """Return [{file, what}] for each package the commits base..head added; a part not read is a 'not read' row."""
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            files = check_sizing.changed_files(repo, base, head)
            added, cannot, _, notes = check_dependencies.check_manifests(repo, base, head, files)
            renames, old_notes = {}, set()
            if notes:
                try:
                    renames = check_dependencies.manifest_move_info(repo, base, head)[0]
                except check_dependencies.CannotCheck:
                    pass
                old_notes = set(check_dependencies.check_manifests(repo, base, base, files + list(renames.values()))[3])
    except (Exception, SystemExit) as error:  # noqa: BLE001 - a fact line never stops a delivery
        return [{"file": "added packages", "what": f"not read: {stop_reason(error, err.getvalue())}"}]
    shown = []
    for note in notes:
        file_path, _, text = note.partition(": ")
        detail = note_detail(repo, base, head, file_path, text, old_notes, renames.get(file_path, file_path))
        if detail is not None:
            shown.append(f"{note} ({detail})" if detail else note)
    rows = [{"file": "added packages", "what": f"not read: {path}: {reason}"} for path, reason in cannot] + [
        package_row(note) for note in shown] + [{"file": path, "what": name} for path, name in added]
    if len(rows) > MAX_PACKAGE_ROWS + 1:  # a cap that hides one row would say less than the row
        cut = len(rows) - MAX_PACKAGE_ROWS
        first = len(cannot) + len(shown)  # source, section, not-compared and not-read rows come first; the tail is cut
        lost = first - MAX_PACKAGE_ROWS
        priority = f" ({lost} of them are source, section, not-compared or not-read rows)" if lost > 0 else ""
        rows[MAX_PACKAGE_ROWS:] = [{"file": "added packages", "what": f"{cut} more not shown{priority}"}]
    return rows
