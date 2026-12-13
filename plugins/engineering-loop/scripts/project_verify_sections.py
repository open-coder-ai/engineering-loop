"""The record's header, tables and sections that status.json and the approved documents fill in."""
import os
import re

import approval_chain
import check_backlog
import project_verify_folder
from loop_md import table_rows
from project_verify_base import CannotCheck, approved_of, cell, folder_mode, folders, is_split, lock_hash, plain, read
from project_verify_base import read_status, rows_of, table, tip
from project_verify_packages import MAX_PACKAGE_ROWS

COUNTED = ("merged", "failed", "parked", "blocked")


def counts_line(status):
    """Return the line that totals the items by state."""
    states = [item["state"] for item in status["items"].values()]
    return "- Items: {} · Merged: {} · Failed: {} · Parked: {} · Blocked: {}".format(
        len(states), *(states.count(name) for name in COUNTED))


def stamp_lines(path, repo):
    """Return the header lines the record must carry for the project branch as it is now.

    A run approved more than once carries a third, the line listing every approval in order.
    """
    if folder_mode(repo):  # a folder project stamps its staging snapshot (project_verify_folder)
        return project_verify_folder.stamp_lines(path, repo)
    folder, inner = folders(path)
    status = read_status(folder)
    approval = approved_of(inner)
    if approval is None:
        raise CannotCheck(f"{os.path.join(inner, 'approval.json')} is missing: the project is not approved")
    return "\n".join([f"- Commit verified: {tip(repo, status['branch'])} · Approval: sha256 {approval} · "
                      f"Project lock: sha256 {lock_hash(inner)}", counts_line(status), *approvals_of(status)])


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
