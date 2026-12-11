"""Write and check a project's final record, project-verify.md, stamped with the branch head, approval and lock."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import unicodedata

import approval_chain
import check_backlog
import check_dependencies
import check_sizing
import check_tool_configs
import hidden_text
import loop_paths
import project_guard
import project_trust
import verify_record
from hidden_text import CODE_SPAN, COMMENT, HTML, TAG, UNESCAPED  # noqa: F401 (the names this module had)
from loop_md import console_replace, section, table_rows

RECORD = "project-verify.md"
SECTIONS = ("Commands run (real output)", "Every goal", "Every rule", "Every item", "Human checks still to do", "Scope")
RESULTS = ("pass", "fail", "cannot tell")
COUNTED = ("merged", "failed", "parked", "blocked")
COMMIT = re.compile(r"Commit verified:\s*(\S+)")
APPROVAL = re.compile(r"Approval:\s*sha256\s+(\S+)")
LOCK = re.compile(r"Project lock:\s*sha256\s+(\S+)")
COUNTS = re.compile(r"Items:\s*(\d+)\s*·\s*Merged:\s*(\d+)\s*·\s*Failed:\s*(\d+)\s*·\s*Parked:\s*(\d+)"
                    r"\s*·\s*Blocked:\s*(\d+)")
FULL = re.compile(r"^[0-9a-f]{40}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
GIT_TIMEOUT = 120
NOT_YET = "not yet verified by the final session's verifier agent"


class CannotCheck(Exception):
    """The record could not be compared with the repository or the folder, so there is no verdict."""


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def sha256(path):
    """Return the sha256 of a file's bytes, or None when it is absent."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def run_git(repo, *args):
    """Return (exit code, stdout) of a git command in a repo; (2, '') when git cannot run."""
    try:
        done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 check=False, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return 2, ""
    return done.returncode, done.stdout.strip()


def is_split(folder):
    """Say whether a folder is a layout-2 split (it holds split.md)."""
    return os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE))


def folders(path):
    """Return (the specs folder holding the record, the folder holding the documents): a split is both, in layout 2.

    Layout 1: (the project's specs folder, its project/ folder), from either one. A layout-2 project folder names no
    split, so it is refused: a record belongs to one split, and nothing picks the split for the person.
    """
    path = os.path.abspath(path)
    if is_split(path):
        return path, path
    if os.path.isfile(os.path.join(path, loop_paths.LAYOUT)):
        raise CannotCheck(f"{path} is laid out in splits: give the folder of the split whose record this is")
    if os.path.basename(path) == "project" and not os.path.isdir(os.path.join(path, "project")):
        path = os.path.dirname(path)
    return path, os.path.join(path, "project")


def read_status(folder):
    """Return the status.json of the project (layout 1) or the split (layout 2); CannotCheck when it is not one."""
    path = os.path.join(folder, "status.json" if is_split(folder) else os.path.join("project", "status.json"))
    try:
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path} cannot be read: {error}") from error
    if not (isinstance(status, dict) and isinstance(status.get("items"), dict) and isinstance(status.get("branch"), str)
            and all(isinstance(item, dict) and isinstance(item.get("state"), str)
                    for item in status["items"].values())):
        raise CannotCheck("status.json is not a project status (a branch and items with states)")
    return status


def tip(repo, branch):
    """Return the commit the project branch is at (origin's when it has one), or raise CannotCheck."""
    for ref in (f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"):
        code, found = run_git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if code == 0 and found:
            return found
    raise CannotCheck(f"cannot find the project branch {branch} in {repo}; fetch it")


def remote_tip(repo, branch):
    """Fetch the project branch from origin and return the commit it is at there: the head a pull request shows.

    Raise CannotCheck when it cannot be fetched, so a record is never judged against a stale copy of the branch.
    """
    if run_git(repo, "check-ref-format", f"refs/heads/{branch}")[0] != 0:
        raise CannotCheck(f"{branch!r} is not a branch name git accepts")
    code, _ = run_git(repo, "fetch", "--quiet", "--no-tags", "origin",
                      f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    found = run_git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}^{{commit}}")
    if code != 0 or found[0] != 0 or not found[1]:
        raise CannotCheck(f"cannot fetch the project branch {branch} from origin in {repo}, so the head the pull "
                          "request shows is unknown; check that origin is reachable and holds the branch")
    return found[1]


def approved_of(inner):
    """Return the approval as status.json records it: a layout-2 split's approved content, else the file hash.

    CannotCheck when a split's approval has no files map.
    """
    path = os.path.join(inner, "approval.json")
    if not is_split(inner):
        return sha256(path)
    try:
        return loop_paths.approved_content(path)
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error


def lock_hash(inner):
    """Return the sha256 of the project's tests-lock.json, or 'none' when it has none."""
    return sha256(os.path.join(inner, "tests-lock.json")) or "none"


def counts_line(status):
    """Return the line that totals the items by state."""
    states = [item["state"] for item in status["items"].values()]
    return "- Items: {} · Merged: {} · Failed: {} · Parked: {} · Blocked: {}".format(
        len(states), *(states.count(name) for name in COUNTED))


def stamp_lines(path, repo):
    """Return the header lines the record must carry for the project branch as it is now.

    A run approved more than once carries a third, the line listing every approval in order.
    """
    folder, inner = folders(path)
    status = read_status(folder)
    approval = approved_of(inner)
    if approval is None:
        raise CannotCheck(f"{os.path.join(inner, 'approval.json')} is missing: the project is not approved")
    return "\n".join([f"- Commit verified: {tip(repo, status['branch'])} · Approval: sha256 {approval} · "
                      f"Project lock: sha256 {lock_hash(inner)}", counts_line(status), *approvals_of(status)])


def visible(char):
    """Return a character, or a visible escape for a control, format, line or paragraph separator one."""
    if char in "\t\n" or unicodedata.category(char) not in ("Cc", "Cf", "Zl", "Zp"):
        return char
    code = ord(char)
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"


def cell(value, inert=False):
    """Return text safe inside a table cell; inert shows hidden characters and stops a tag, span, link or URL acting."""
    text = str(value or "")
    if inert:
        text = "".join(map(visible, text.replace("\\", "\\\\").replace("<", "\\<")))
        text = text.replace("`", "\\`").replace("](", "]\\(").replace("://", "\\://")
        text = re.sub(r"(?i)www\.", lambda found: found.group()[:3] + "\\.", text)
        text = re.sub(r"(?<=[\w.+-])@(?=[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b)", "\\\\@", text)
    return " ".join(text.replace("|", "\\|").split())


def table(head, rows, inert=False):
    """Return a markdown table."""
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    return lines + ["| " + " | ".join(cell(value, inert) for value in row) + " |" for row in rows]


def rows_of(text, heading):
    """Return the body rows of the table under a heading."""
    return [cells for cells in table_rows(section(text, heading)) if cells and cells[0]]


def feature_items(split):
    """Return a split's runnable features in the shape of a backlog's items: (name, title, fields, must lines)."""
    import project_run
    wanted = {one["id"] for one in project_run.parse_features(split)}
    return [check_backlog.parse_feature(name, text or "") for name, _, text in check_backlog.read_features(split)
            if name in wanted]


def goals_of(inner):
    """Return [(goal ID, goal text, [items naming it])] from the approved brief and backlog."""
    brief = read(os.path.join(inner, "brief.md")) or ""
    items = feature_items(inner) if is_split(inner) else check_backlog.parse_items(
        read(os.path.join(inner, "backlog.md")) or "")
    found = []
    for cells in rows_of(brief, "Goals"):
        if re.fullmatch(check_backlog.ID_FORMS["G"], cells[0]):
            named = [token for token, _, fields, _ in items if cells[0] in check_backlog.words(fields.get("Goals", ""))]
            found.append((cells[0], cells[1] if len(cells) > 1 else "", named))
    return found


def rules_of(inner):
    """Return [(rule ID, rule text, rule test file)] from the approved rules.md."""
    text = read(os.path.join(inner, "rules.md")) or ""
    return [(cells[0], cells[1] if len(cells) > 1 else "", cells[3] if len(cells) > 3 else "")
            for cells in table_rows(text.splitlines()) if re.fullmatch(check_backlog.ID_FORMS["P"], cells[0])]


def humans_of(inner):
    """Return [(check ID, check text, items)] from the approved human-checks.md."""
    text = read(os.path.join(inner, "human-checks.md")) or ""
    return [(cells[0], cells[1] if len(cells) > 1 else "", cells[3] if len(cells) > 3 else "")
            for cells in table_rows(text.splitlines()) if re.fullmatch(check_backlog.ID_FORMS["H"], cells[0])]


def permissions_line(status):
    """Return the header line naming the permission mode each session ran in, or none yet."""
    modes = status.get("totals", {}).get("modes") or {}
    shown = ", ".join(f"{name} ({number} sessions)" for name, number in modes.items())
    return "- Permissions: " + (shown or "none yet")


def item_rows(status, under=None):
    """Return the 'Every item' rows the status says: ID, state, commit verified, reason.

    `under` is {feature: approval number} for a feature merged under one of an amended run's approvals; its reason
    names that number.
    """
    under = under or {}
    return [[name, item["state"], item.get("commit") or "",
             "; ".join(one for one in (item.get("reason") or "", f"merged under approval {under[name]}"
                                       if name in under else "") if one)]
            for name, item in status["items"].items()]


def approvals_of(status):
    """Return the record's 'Approvals in order' line as a list of zero or one lines; CannotCheck on a bad chain."""
    try:
        line = approval_chain.approvals_line(status)
    except approval_chain.ChainError as error:
        raise CannotCheck(str(error)) from error
    return [line] * (line is not None)


def merged_under(folder, status):
    """Return {feature: number of the approval it was reserved under} for an amended run's merged features."""
    try:
        if len(approval_chain.chain(status)) < 2:
            return {}
        names = [name for name in approval_chain.merged(status) if is_split(folder)]
        found = {name: approval_chain.number_of(status, approval_chain.reserved_content(os.path.join(folder, name)))
                 for name in names}
    except approval_chain.ChainError as error:
        raise CannotCheck(str(error)) from error
    return {name: number for name, number in found.items() if number}


TEST_CHANGES = "Test changes an agent approved"
TEST_CHANGES_INTRO = ("A locked test an item changed with a reviewing agent's approval, delivered without a park: the "
                      "person who merges reviews each change here (owner decision 2026-12-03).")


def test_change_rows(status):
    """Return the rows of every agent-approved test change status.json records: item, file, reason, approver, hashes."""
    return [[name, change.get("file"), change.get("reason"), change.get("approved_by"), change.get("from"),
             change.get("to")] for name, item in status["items"].items() for change in item.get("test_changes") or []]


def plain(value):
    """Return text a table cell shows as written on GitHub: a backslash and a '<' are escaped, so no tag is read."""
    return str(value or "").replace("\\", "\\\\").replace("<", "\\<")


def test_change_lines(status):
    """Return the record's section listing the agent-approved test changes, or nothing when there are none."""
    rows = test_change_rows(status)
    if not rows:
        return []
    return ["", f"## {TEST_CHANGES}", "", TEST_CHANGES_INTRO, "",
            *table(("Item", "File", "Reason", "Approved by", "From (sha256)", "To (sha256)"),
                   [[plain(value) for value in row] for row in rows])]


def test_change_problems(text, status):
    """Return what differs between the record's agent-approved test changes and the ones status.json records."""
    want = [[cell(plain(value)) for value in row] for row in test_change_rows(status)]
    have = [[value.replace("\\|", "|") for value in cells] for cells in rows_of(text, TEST_CHANGES)]
    want = [[value.replace("\\|", "|") for value in row] for row in want]
    if want != have:
        return [f"the section '## {TEST_CHANGES}' is not the rows status.json records ({len(want)} change(s)); the "
                "person who merges reviews each one there: copy the driver's rows exactly, once"]
    return []


TOOL_CONFIGS = "Tool configs an item changed"
TOOL_CONFIGS_INTRO = ("A lint, formatter, type-check, coverage or test-runner setting an item changed: a fact for the "
                      "person who merges, who looks at each. It refuses nothing.")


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


def tool_config_rows(status, key="tool_configs"):
    """Return the rows of every change status.json records under key: item, file, what changed."""
    return [[name, change.get("file"), change.get("what")] for name, item in status["items"].items()
            for change in item.get(key) or []]


def tool_config_lines(status):
    """Return the record's section listing the tool config changes, or nothing when there are none."""
    rows = tool_config_rows(status)
    if not rows:
        return []
    return ["", f"## {TOOL_CONFIGS}", "", TOOL_CONFIGS_INTRO, "",
            *table(("Item", "File", "What changed"), [[plain(value) for value in row] for row in rows])]


def tool_config_problems(text, status):
    """Return what differs between the record's tool config changes and the ones status.json records."""
    want = [[cell(plain(value)) for value in row] for row in tool_config_rows(status)]
    have = [[value.replace("\\|", "|") for value in cells] for cells in rows_of(text, TOOL_CONFIGS)]
    want = [[value.replace("\\|", "|") for value in row] for row in want]
    if want != have:
        return [f"the section '## {TOOL_CONFIGS}' is not the rows status.json records ({len(want)} change(s)); the "
                "person who merges reads each one there: copy the driver's rows exactly, once"]
    return []


PACKAGES = "Packages an item added"
PACKAGES_INTRO = ("A package an item's commits added to a manifest the checker reads (package.json, requirements.txt, "
                  "pyproject.toml, Cargo.toml, go.mod): a fact for the person who merges, who looks at each. "
                  "Delivery did not stop for it. Not listed: a version, hash or feature change of a package "
                  "already there, a branch, tag or commit of a git source, a file URL moved to another path on the "
                  "same host, a path dependency pointed at another path, a package moved between sections (only "
                  "package.json's move into dependencies is listed), a lockfile change. A source that moved to a "
                  "git, URL or path, a new registry or index, and a bundled package are listed. After "
                  f"{MAX_PACKAGE_ROWS} rows one row says how many more are not shown.")


def package_lines(status):
    """Return the record's section: what is and is not listed, and a table of the added packages when there are any."""
    rows = tool_config_rows(status, "packages")
    if not rows:
        return ["", f"## {PACKAGES}", "", PACKAGES_INTRO]
    return ["", f"## {PACKAGES}", "", PACKAGES_INTRO, "",
            *table(("Item", "Manifest", "Package"), rows, True)]


def package_problems(text, status):
    """Return what differs between the record's added packages and the ones status.json records."""
    want = [[cell(value, True).replace("\\|", "|") for value in row]
            for row in tool_config_rows(status, "packages")]
    have = [[value.replace("\\|", "|") for value in cells] for cells in rows_of(text, PACKAGES)]
    if want != have:
        return [f"the section '## {PACKAGES}' is not the rows status.json records ({len(want)} package(s)); copy the "
                "driver's rows exactly, once"]
    return []


def build(path, repo, commands):
    """Return a record for the project branch as it is now: what the driver knows filled in, the rest 'cannot tell'.

    commands is [(command, note)] the driver ran on the branch head and saw pass. The final session's verifier agent
    replaces the goal, rule and scope rows with its own judgement; the human check rows stay the approved ones.
    """
    folder, inner = folders(path)
    status = read_status(folder)
    lines = [f"# Project verify: {status.get('project') or 'project'}", "",
             stamp_lines(path, repo), permissions_line(status), "",
             "## Commands run (real output)",
             *table(("Command", "Result", "Notes"), [(c, "pass", n) for c, n in commands]),
             "", "## Every goal", *table(("ID", "Goal", "Items", "Result", "Reason"),
                                         [(g, text, ", ".join(named) or "none", "cannot tell", NOT_YET)
                                          for g, text, named in goals_of(inner)]),
             "", "## Every rule", *table(("ID", "Rule", "Rule test (file)", "Ran and passed", "Result"),
                                         [(p, text, test, "", "cannot tell") for p, text, test in rules_of(inner)]),
             "", "## Every item", *table(("ID", "State", "Commit verified", "Reason"),
                                                          item_rows(status, merged_under(inner, status))),
             "", "## Human checks still to do", *table(("ID", "Check", "Items"), humans_of(inner)),
             *project_guard.section_lines(status), *test_change_lines(status),
             *tool_config_lines(status), *package_lines(status),
             "", "## Scope",
             "- Built but in no item: not yet checked \u00b7 In \"Not doing\" but built: not yet checked", ""]
    return "\n".join(lines)


def git_out(folder, *args):
    """Return git's stdout for a command run in the specs repo, or None when it fails."""
    try:
        done = loop_paths.run_in(folder, args, capture_output=True, check=False, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return None  # a refused config is a clean refusal, never a crash
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def is_committed(folder, relative):
    """Return True when the file on disk has the blob git holds at HEAD, however its line endings are checked out."""
    kept = git_out(folder, "rev-parse", f"HEAD:./{relative}")
    path = os.path.join(folder, relative)
    if kept is None or not os.path.isfile(path):
        return False
    return kept == git_out(folder, "hash-object", "--path", relative, "--", relative)


def header_problems(text, status, repo, inner, head=None):
    """Return what is wrong with the stamp and the counts against the branch (at head), the approval and the lock."""
    found, head = [], head or tip(repo, status["branch"])
    commit, approval, lock = (pattern.search(text) for pattern in (COMMIT, APPROVAL, LOCK))
    commit, approval, lock = (match.group(1).lower() if match else None for match in (commit, approval, lock))
    if not (commit and FULL.match(commit)):
        found.append("'Commit verified:' must be followed by the full 40-character hash of the project branch head.")
    elif commit != head:
        found.append(f"the record verified {commit[:12]}, but {status['branch']} is now at {head[:12]}. Verify again.")
    if not (approval and HASH.match(approval)):
        found.append("'Approval: sha256' must be followed by the 64-character hash of approval.json.")
    elif approval != approved_of(inner) or approval != status.get("approval"):
        found.append("the approval hash is not the one of approval.json and status.json. The project was approved "
                     "again, or a file was changed; verify again.")
    if not (lock and (lock == "none" or HASH.match(lock))):
        found.append("'Project lock: sha256' must be followed by the hash of tests-lock.json, or none.")
    elif lock != lock_hash(inner):
        found.append("tests-lock.json is not the project lock that was verified. Verify again.")
    wanted = approvals_of(status)
    if [line.rstrip() for line in re.findall(r"^- Approvals in order:.*$", text, re.MULTILINE)] != wanted:
        found.append("the 'Approvals in order' line is not the approvals status.json records: it lists every approval "
                     "of an amended run, once, in order, and none for a run approved once. Verify again.")
    shown = COUNTS.search(text)
    if not shown:
        found.append("the 'Items: n · Merged: n · Failed: n · Parked: n · Blocked: n' line is missing.")
    elif counts_line(status) != "- " + shown.group(0):
        found.append(f"the item counts differ from status.json ({counts_line(status)[2:]}).")
    return found


def item_problems(text, status, under=None):
    """Return what is wrong with the item table: each row equal to status.json."""
    found, table_ = [], rows_of(text, "Every item")
    seen = [cells[0] for cells in table_]
    found += [f"item table: {name} is listed more than once." for name in dict.fromkeys(seen) if seen.count(name) > 1]
    for name, state, commit, reason in item_rows(status, under):
        rows = [cells + [""] * (4 - len(cells)) for cells in table_ if cells[0] == name]
        if not rows:
            found.append(f"item table: {name} is in status.json but has no row.")
            continue
        got = rows[0][:4]
        want = [name, state, commit, " ".join(reason.replace("|", "/").split())]
        got[3] = " ".join(got[3].replace("|", "/").split())
        if got != want:
            found.append(f"item table: the row of {name} differs from status.json ({state}, "
                         f"{commit[:12] or 'no commit'}{', ' + reason if reason else ''}).")
    found += [f"item table: {name} is not in status.json." for name in dict.fromkeys(seen)
              if name not in status["items"]]
    return found


def branch_order(repo, tip_):
    """Return {commit: position} for every commit on the branch, children before parents; raise CannotCheck."""
    code, out = run_git(repo, "rev-list", "--topo-order", tip_)
    if code != 0:
        raise CannotCheck(f"git cannot list the commits of {tip_[:12]} in {repo}")
    return {commit: at for at, commit in enumerate(out.split())}


def line_problems(kept, order, repo, branch):
    """Return a finding for each pair of delivered commits, adjacent in branch order, where neither holds the other.

    Sorted parents first, the commits are in one line exactly when each holds the one before it, so this takes one
    git call per item, not one per pair.
    """
    names = sorted(kept, key=lambda name: order[kept[name]], reverse=True)
    return [f"item table: the commits of {one} and {other} are not in one line on {branch}; the driver "
            "fast-forwards the branch, so each delivered tip contains the one before."
            for one, other in zip(names, names[1:])
            if run_git(repo, "merge-base", "--is-ancestor", kept[one], kept[other])[0] != 0]


def delivery_problems(status, repo, head=None):
    """Return what is wrong with the merged commits: on the branch (at head), one per item, in the line it pushed."""
    found, tip_, kept = [], head or tip(repo, status["branch"]), {}
    accept = "project_run.py accept --repo PATH [--split SPLIT]"
    on_branch = branch_order(repo, tip_)
    for name, item in status["items"].items():
        commit = str(item.get("commit") or "")
        if item["state"] != "merged":
            continue
        if not FULL.match(commit) or commit not in on_branch:
            found.append(f"item table: {name} says merged, but its commit is not on {status['branch']} in git.")
        elif commit in kept.values():
            holder = next(other for other, held in kept.items() if held == commit)
            found.append(f"item table: {name} and {holder} name the same commit {commit[:12]}; each item is delivered "
                         "at a tip of its own.")
        else:
            kept[name] = commit
    found += line_problems(kept, on_branch, repo, status["branch"])
    moved = project_trust.tip_problem(status, tip_)
    if moved:
        found.append(f"{moved}: a commit no item delivered is on the branch. A person reads it, then sets "
                     f"\"delivered_tip\" in status.json to {tip_} and runs {accept}.")
    return found + project_trust.outside_problems(status, accept) + [
        f"processes kept starting under the driver after a step ({one.get('at')}: {one.get('what')}); a person checks "
        f"they are gone, then removes the entry from \"orphans\" in status.json and runs {accept}." for one in
        status.get("orphans") or []]


def human_problems(text, inner):
    """Return how the record's human-check table differs from the approved human-checks.md: IDs, text and items."""
    heading, same = "human checks still to do", lambda value: " ".join(value.split())
    wanted = {check: (same(words), same(items)) for check, words, items in humans_of(inner)}
    shown = COMMENT.sub(lambda found: found.group("code") or found.group("even"), text)  # a row in a comment is unseen
    rows = [cells + [""] * (3 - len(cells)) for cells in rows_of(shown, "Human checks still to do")]
    ids = [cells[0] for cells in rows]
    found = [f"{heading}: {name} is an approved human check but has no row." for name in wanted if name not in ids]
    found += [f"{heading}: {name} is not in the approved human-checks.md." for name in dict.fromkeys(ids)
              if name not in wanted]
    found += [f"{heading}: {name} has more than one row." for name in dict.fromkeys(ids) if ids.count(name) > 1]
    found += [f"{heading}: the row of {cells[0]} has {len(cells)} cells; it must have 3 (ID, check, items)."
              for cells in rows if len(cells) > 3]
    lines = section(text, "Human checks still to do")
    hidden = [("a code fence", any(line.strip().startswith(("```", "~~~")) for line in lines)),
              ("<details>", any(re.match(r"\s*<details\b", line, re.I) for line in lines)),
              ("<pre>", any(re.match(r"\s*<pre\b", line, re.I) for line in lines)),
              ("lines indented as code", any(line.strip() and re.match(r" {4}", line.expandtabs(4)) for line in lines)),
              ("HTML (a comment or a tag)", any(HTML.search(re.sub(CODE_SPAN, "", line)) for line in lines))]
    found += [f"{heading}: the section holds {what}; write the table as a table, so a person sees the checks."
              for what, there in hidden if there]
    return found + [f"{heading}: the row of {cells[0]} differs from human-checks.md ({'; '.join(wanted[cells[0]])})."
                    for cells in rows if cells[0] in wanted and ids.count(cells[0]) == 1
                    and (same(cells[1]), same(cells[2])) != wanted[cells[0]]]


def backlog_problems(text, status, inner):
    """Return what is missing or invented: every approved backlog item listed, extras only R### repair items."""
    import project_run
    if is_split(inner):
        wanted, repair = [one["id"] for one in project_run.parse_features(inner)], r"repair-\d+"
    else:
        wanted, repair = [item["id"] for item in project_run.parse_backlog(
            read(os.path.join(inner, "backlog.md")) or "")], r"R\d+"
    found = []
    for where, names in (("status.json", list(status["items"])), ("item table", [row[0] for row in rows_of(
            text, "Every item")])):
        found += [f"{where}: {name} is in the approved backlog but is not listed." for name in wanted
                  if name not in names]
        found += [f"{where}: {name} is not in the approved backlog and is not a repair item "
                  f"({'repair-1, repair-2' if is_split(inner) else 'R001, R002'}, ...)."
                  for name in dict.fromkeys(names) if name not in wanted and not re.fullmatch(repair, name)]
    return found


def stub_problems(text):
    """Return the rows that are still the template's or the driver's stub: a placeholder or 'not yet' left unjudged."""
    found = []
    for name in SECTIONS:
        for cells in rows_of(text, name):
            if any(re.fullmatch(r"\[[^\]]*\]", one) for one in cells):
                found.append(f"{name.lower()}: the row of {cells[0]} still holds the template's placeholder text.")
    found += [f"every goal: {cells[0]} is still the driver's stub; the verifier must judge it." for cells in
              rows_of(text, "Every goal") if NOT_YET in cells]
    found += [f"every rule: {cells[0]} is still the driver's stub (cannot tell, nothing ran); write why it cannot be "
              "told, or run its test." for cells in rows_of(text, "Every rule")
              if len(cells) > 4 and cells[4].lower() == "cannot tell" and not cells[3]]
    if any("not yet checked" in line or re.search(r"\[[^\]]*\]", line) for line in section(text, "Scope")):
        found.append("scope: the line is still the stub; say what was built outside the items and what \"Not doing\" "
                     "built.")
    return found


def judged_problems(text, inner, status):
    """Return what is wrong with the command, goal and rule tables, and the sections the record must have."""
    found = [f"the section '## {name}' is missing." for name in SECTIONS
             if not any(line.strip().lower() == f"## {name}".lower() for line in text.splitlines())]
    commands, preflight = rows_of(text, "Commands run (real output)"), read(os.path.join(inner, "preflight.md")) or ""
    import project_run
    try:
        wanted = project_run.suite_of({"cfg": project_run.read_preflight(preflight)}, status)
    except project_run.Refused as error:
        raise CannotCheck(str(error)) from error
    ran = {cells[0].strip("` ") for cells in commands if len(cells) > 1 and cells[1].lower() == "pass"}
    found += [f"commands run: `{command}` is in preflight.md's suite but has no 'pass' row." for command in wanted
              if command not in ran]
    found += [f"commands run: `{cells[0]}` is '{cells[1] if len(cells) > 1 else ''}', not pass; the project branch "
              "must be green." for cells in commands if len(cells) < 2 or cells[1].lower() != "pass"]
    for heading, wanted_ids, width in (("Every goal", [g for g, *_ in goals_of(inner)], 5),
                                       ("Every rule", [p for p, *_ in rules_of(inner)], 5)):
        table_ = [cells + [""] * (width - len(cells)) for cells in rows_of(text, heading)]
        ids = [cells[0] for cells in table_]
        found += [f"{heading.lower()}: {name} has no row." for name in wanted_ids if name not in ids]
        found += [f"{heading.lower()}: {name} is not in the approved project." for name in dict.fromkeys(ids)
                  if name not in wanted_ids]
        found += [f"{heading.lower()}: {name} has more than one row." for name in dict.fromkeys(ids)
                  if ids.count(name) > 1]
        for cells in table_:
            result = cells[3 if heading == "Every goal" else 4].lower()
            if result not in RESULTS:
                found.append(f"{heading.lower()}: {cells[0]} result is '{result}'; it must be pass, fail or "
                             "cannot tell.")
            elif heading == "Every goal" and result != "pass" and not cells[4]:
                found.append(f"every goal: {cells[0]} is '{result}' with no reason.")
            elif heading == "Every rule" and result == "pass" and (not cells[2] or verify_record.ran_verdict(cells[3])
                                                                   or not cells[3]):
                found.append(f"every rule: {cells[0]} is a pass but names no rule test, or its 'Ran and passed' is no "
                             "proof of a passing run.")
    return found


def feature_problems(folder, status):
    """Return what is wrong with each feature's own approval in a split: its files, its split content, its presence.

    A feature the status lists must be approved. One with an approval.json must still match it and the split content
    approved now, listed or not. An unapproved folder the status does not list is a draft the record leaves out. A
    feature merged under an earlier approval of an amended run is judged against the approval chain: its split content
    and its committed item.json must be one of the approvals, and a feature not merged is judged against the last.
    """
    import loop_features
    try:
        chain, merged = approval_chain.contents(status), approval_chain.merged(status)
    except approval_chain.ChainError as error:
        raise CannotCheck(str(error)) from error
    found, names = [], {name: path for name, path in loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE).items()}
    for name, path in names.items():
        listed = name in status["items"]
        record = os.path.join(path, loop_paths.APPROVAL_FILE)
        if loop_features.is_dropped(path) and not listed:
            continue
        if not os.path.isfile(record):
            found += [f"feature {name}: the status lists it but it has no approval.json."] * listed
            continue
        allowed = chain if name in merged else None
        try:
            problems = check_backlog.feature_approval_findings(path, allowed)
            content = json.loads(read(record) or "")["split_content"]
        except (ValueError, KeyError, TypeError) as error:
            raise CannotCheck(f"the approval of the feature {name} cannot be read: {error}") from error
        if (status["items"].get(name) or {}).get("own_spec"):
            problems = [one for one in problems if one != "spec.md was added after approval"]
        if content not in (chain if name in merged else {status.get("approval")}):
            problems.append("it was approved with split documents other than the ones approved now")
        reserved = approval_chain.reserved_content(path) if name in merged else None
        if reserved is not None and reserved not in chain:
            problems.append("its item.json was reserved under split documents outside the approval chain")
        elif reserved is not None and reserved != content:
            problems.append(f"its item.json was reserved under approval {approval_chain.number_of(status, reserved)} "
                            f"but its approval is under approval {approval_chain.number_of(status, content)}")
        found += [f"feature {name}: its approval no longer stands: {one}." for one in problems]
    return found


def history_problems(folder, status):
    """Return a finding for each earlier approval of an amended run that no approval.json the specs repo held had.

    A chain status.json holds is trusted here only for the approvals the split's committed history shows: a
    hand-written entry names a content nobody approved.
    """
    try:
        entries = approval_chain.chain(status)
    except approval_chain.ChainError as error:
        raise CannotCheck(str(error)) from error
    if len(entries) < 2:
        return []
    if git_out(folder, "rev-parse", "--is-shallow-repository") != "false":
        raise CannotCheck("the specs repo is a shallow clone (or its depth is unknown), so the approvals of an amended "
                          "run cannot be checked against its history; fetch the full history")
    commits = git_out(folder, "log", "--format=%H", "--", loop_paths.APPROVAL_FILE)
    if commits is None:
        raise CannotCheck("the history of the split's approval.json cannot be read, so its approval chain cannot be "
                          "checked")
    held = {approval_chain.content_of(git_out(folder, "show", f"{commit}:./{loop_paths.APPROVAL_FILE}") or "")
            for commit in commits.split()}
    return [f"approvals: entry {one['n']} ({one['hash'][:12]}) is no approval the split's history holds."
            for one in entries[:-1] if one["hash"] not in held]


def split_branch_problems(folder, status):
    """Return the finding when a split's status names another branch than project/[split]: no split shares a branch."""
    want = f"project/{os.path.basename(folder)}"
    if is_split(folder) and status["branch"] != want:
        return [f"status.json names the branch {status['branch']}, and the split {os.path.basename(folder)} delivers "
                f"to {want}: no other split's branch is ever shared."]
    return []


def findings(path, repo, saved=True, stubs=True, remote=None):
    """Return every reason the record does not stand; saved: status.json, the record and run summaries committed.

    path is the project's specs folder (layout 1) or the split's folder (layout 2).

    stubs: every row judged. remote (saved when not given): the branch head is fetched from origin, the head the pull
    request shows, and CannotCheck is raised when it cannot be.
    """
    folder, inner = folders(path)
    status, record = read_status(folder), os.path.join(folder, RECORD)
    try:
        verify_record.refuse_unsafe(record)
    except verify_record.CannotJudge as error:
        return [str(error)]
    text = read(record)
    if text is None:
        return [f"{record} is missing. Run 'project_run.py finish', then have the final session fill it."]
    found = [f"{RECORD} holds {what}, which GitHub does not show as written; the person who merges reads this "
             "record there, so write it as plain Markdown (a tag or a marker in a `code span`)"
             for what in hidden_text.hiding(text)]
    raw, text = text, hidden_text.mask(text)  # sections are read as GitHub shows them: no comment, no fenced line
    if saved:
        summaries = [(f"{name}'s run-summary.md", f"{item['spec']}/run-summary.md")
                     for name, item in status["items"].items() if item.get("guard_scan") and item.get("spec")]
        status_file = "status.json" if is_split(folder) else "project/status.json"
        for name, relative in (("status.json", status_file), (RECORD, RECORD), *summaries):
            if not is_committed(folder, relative):
                found.append(f"{name} is not committed in the specs repo as it is on disk; commit it, then check "
                             "again.")
    try:
        approval = check_backlog.approval_findings(inner)
    except (ValueError, SystemExit) as error:
        raise CannotCheck(f"the project folder cannot be checked against its approval: {error}") from error
    found += [f"project approval: {line}." for line in approval]
    head = remote_tip(repo, status["branch"]) if (saved if remote is None else remote) else None
    found += split_branch_problems(folder, status) + (feature_problems(folder, status) if is_split(folder) else [])
    found += history_problems(folder, status) if is_split(folder) else []
    found += header_problems(text, status, repo, inner, head) + item_problems(text, status, merged_under(inner, status))
    found += delivery_problems(status, repo, head)
    found += backlog_problems(text, status, inner) + judged_problems(text, inner, status) + human_problems(raw, inner)
    found += project_guard.record_problems(text, status) + project_guard.summary_problems(folder, status)
    found += test_change_problems(text, status) + tool_config_problems(text, status) + package_problems(text, status)
    return found + (stub_problems(text) if stubs else [])


def main(argv=None):
    """Run stamp or check; exit 0 when the record stands, 1 when it does not, 2 when it cannot be checked."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("stamp", "print the header lines the record must carry for the project branch as it is now"),
                       ("check", "is the record well formed, current, and equal to status.json")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("folder", help="the project's specs folder (the one holding project/), or the split's folder")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    try:
        if args.command == "stamp":
            print(stamp_lines(args.folder, args.repo))
            return 0
        found = findings(args.folder, args.repo)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"project verify: REFUSED ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    print("project verify: pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
