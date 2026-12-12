"""The loop gate's record-complete rule: the spec folder is committed before merge."""
import json
import os
import re
from gate_base import git, names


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
