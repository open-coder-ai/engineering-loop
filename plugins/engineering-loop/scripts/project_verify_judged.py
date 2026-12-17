"""What is wrong with the record's tables, the features' approvals and the approval chain."""
import json
import os
import re

import approval_chain
import check_backlog
import folder_lock
import folder_specs_verify
import loop_paths
import verify_record
from hidden_text import COMMENT, HTML, strip_code
from loop_md import section
from project_verify_base import NOT_YET, CannotCheck, git_out, is_split, read, rows_of
from project_verify_sections import goals_of, humans_of, rules_of

SECTIONS = ("Commands run (real output)", "Every goal", "Every rule", "Every item", "Human checks still to do", "Scope")
RESULTS = ("pass", "fail", "cannot tell")


def html_hides(lines):
    """Say whether a line holds HTML (a comment or a tag) outside a code span; each line is read in linear time."""
    return any(HTML.search(strip_code(line)) for line in lines)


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
    lines = section(text, "Human checks still to do", raw=True)  # as written: a comment is what it looks for
    hidden = [("a code fence", any(line.strip().startswith(("```", "~~~")) for line in lines)),
              ("<details>", any(re.match(r"\s*<details\b", line, re.I) for line in lines)),
              ("<pre>", any(re.match(r"\s*<pre\b", line, re.I) for line in lines)),
              ("lines indented as code", any(line.strip() and re.match(r" {4}", line.expandtabs(4)) for line in lines)),
              ("HTML (a comment or a tag)", html_hides(lines))]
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
    try:
        plain = folder_specs_verify.history_findings(folder, entries)  # a plain specs folder: its snapshots, not git
    except folder_lock.Refused as error:
        raise CannotCheck(str(error)) from error
    if plain is not None:
        return plain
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
