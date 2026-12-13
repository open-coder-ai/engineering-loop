"""Write and check a project's final record, project-verify.md, stamped with the branch head, approval and lock."""
import argparse
import os
import posixpath
import re
import sys

import check_backlog
import hidden_text
import project_guard
import project_trust
import project_verify_branch
import project_verify_folder
import verify_record
from hidden_text import CODE_SPAN, COMMENT, HTML, TAG, UNESCAPED  # noqa: F401 (the names this module had)
from loop_md import console_replace
from project_verify_base import NOT_YET, CannotCheck, approved_of, cell, folder_mode, folders, git_out  # noqa: F401
from project_verify_base import is_committed, is_split, lock_hash, plain, read, read_status, remote_tip  # noqa: F401
from project_verify_base import rows_of, run_git, sha256, table, tip, visible  # noqa: F401
from project_verify_judged import backlog_problems, feature_problems, history_problems
from project_verify_judged import human_problems, judged_problems, split_branch_problems, stub_problems
from project_verify_packages import MAX_PACKAGE_ROWS, packages_added, tool_configs_changed  # noqa: F401
from project_verify_sections import PACKAGES, PACKAGES_INTRO, TEST_CHANGES, TOOL_CONFIGS  # noqa: F401
from project_verify_sections import approvals_of, counts_line, goals_of, humans_of, item_rows
from project_verify_sections import merged_under, package_lines, package_problems, permissions_line
from project_verify_sections import rules_of, stamp_lines, test_change_lines, test_change_problems
from project_verify_sections import tool_config_lines, tool_config_problems

RECORD = "project-verify.md"
COMMIT = re.compile(r"Commit verified:\s*(\S+)")
APPROVAL = re.compile(r"Approval:\s*sha256\s+(\S+)")
LOCK = re.compile(r"Project lock:\s*sha256\s+(\S+)")
COUNTS = re.compile(r"Items:\s*(\d+)\s*·\s*Merged:\s*(\d+)\s*·\s*Failed:\s*(\d+)\s*·\s*Parked:\s*(\d+)"
                    r"\s*·\s*Blocked:\s*(\d+)")
FULL = re.compile(r"^[0-9a-f]{40}$")
HASH = re.compile(r"^[0-9a-f]{64}$")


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


def header_problems(text, status, repo, inner, head=None):
    """Return what is wrong with the stamp and the counts against the branch (at head), the approval and the lock."""
    if folder_mode(repo):  # no branch: the staging snapshot is stamped (project_verify_folder)
        return project_verify_folder.header_problems(text, status, repo, inner, head)
    found, head = [], head or tip(repo, status["branch"])
    commit = COMMIT.search(text)
    commit = commit.group(1).lower() if commit else None
    if not (commit and FULL.match(commit)):
        found.append("'Commit verified:' must be followed by the full 40-character hash of the project branch head.")
    elif commit != head:
        found.append(f"the record verified {commit[:12]}, but {status['branch']} is now at {head[:12]}. Verify again.")
    return found + stamp_problems(text, status, inner)


def stamp_problems(text, status, inner):
    """Return what is wrong with the approval, the lock, the approvals line and the counts: both modes check these."""
    found = []
    approval, lock = (APPROVAL.search(text), LOCK.search(text))
    approval, lock = (match.group(1).lower() if match else None for match in (approval, lock))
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


def delivery_problems(status, repo, head=None):
    """Return what is wrong with the merged commits: on the branch (at head), one per item, in the line it pushed."""
    if folder_mode(repo):  # no commits: each merged item names a snapshot of the staging chain
        return project_verify_folder.delivery_problems(status, repo)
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
    found += project_verify_branch.line_problems(kept, on_branch, repo, status["branch"])
    moved = project_trust.tip_problem(status, tip_)
    if moved:
        found.append(f"{moved}: a commit no item delivered is on the branch. A person reads it, then sets "
                     f"\"delivered_tip\" in status.json to {tip_} and runs {accept}.")
    return found + project_trust.outside_problems(status, accept) + [
        f"processes kept starting under the driver after a step ({one.get('at')}: {one.get('what')}); a person checks "
        f"they are gone, then removes the entry from \"orphans\" in status.json and runs {accept}." for one in
        status.get("orphans") or []]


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
    if saved and (not folder_mode(repo) or project_verify_folder.in_git(folder)):  # no git: nothing to commit-check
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
    if folder_mode(repo):  # no remote: the staging chain's newest entry is the head
        head = project_verify_folder.chain_tip(repo)
    else:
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
