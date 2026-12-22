"""Two of the loop gate's rules: the spec folder is committed before merge; a split's final pull request."""
import json
import os
import re

import loop_paths
import gate_has_project
from gate_base import CannotCheck, git, names


def rule_specs_recorded(paths, folder):
    """The record is complete before merge: the spec folder, but for .run/ and result.json, is committed.

    An untracked file an interrupted write left (loop_md.write_atomic's .write-*.tmp, keep_run_log's .tmp-keep-*; by
    its whole name) is named for removal, not committed.
    """
    if folder is None:
        return []
    working = os.path.join(folder, ".run")
    result = os.path.join(folder, "result.json")
    pending = git(paths["specs"], "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames", "--",
                  folder, f":(exclude){working}", f":(exclude){result}")
    entries = names(pending)
    strays = [entry[3:] for entry in entries if entry.startswith("?? ")
              and re.fullmatch(r"\.(?:write-[A-Za-z0-9_]+\.tmp|tmp-keep-[A-Za-z0-9_]+)", entry[3:].rsplit("/", 1)[-1])]
    findings = []
    if len(strays) < len(entries):
        findings.append(f"specs repo: {folder} has changes that are not committed. Commit them in the specs repo.")
    if strays:
        shown = ", ".join(map(json.dumps, strays))
        findings.append(f"specs repo: {folder} holds {shown}, left by an interrupted write. It is not part of the "
                        "record: remove it, and do not commit it.")
    return findings


def rule_final_pr2(repo, paths, branch):
    """Rule 7 for layout 2: a pull request from project/[split] needs a current [split]/project-verify.md, judged by
    project_verify on the split's folder, and about this branch."""
    split = os.path.join(paths["folder"], branch.split("/", 1)[1])
    if not os.path.isfile(os.path.join(split, loop_paths.SPLIT_FILE)):
        return [f"final pull request: {branch} is the branch of no split of this project ({split} has no split.md)."]
    project_verify = gate_has_project.load("project_verify")
    try:
        found = project_verify.findings(split, repo)
        wrong = project_verify.read_status(split)["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]
