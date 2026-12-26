"""The loop gate's approval and item rules: the commit message, item.json, and the approved split and feature."""
import gate_has_project
import hashlib
import os
import subprocess
import json

import check_backlog
import gate_layout2
import loop_paths
import records_looked
from gate_base import CannotCheck, committed_file
from gate_rules_locks import rule_project_lock, working_file

on_chain = gate_has_project.Part("approval_chain")


def commit_message(path):
    """Return the text of a commit-message file (a BOM is dropped), or None when it cannot be opened.

    Bytes that are not UTF-8 raise UnicodeDecodeError, so the gate says "could not check" (exit 2), as it always has.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError:
        return None


def rule_commit_attribution(message):
    """Refuse a commit message with a co-author trailer naming a model, or a link to an agent session.

    It uses the pull-request text check's matcher, so the two cannot differ. A finding names the line and the rule,
    never the text.
    """
    import pr_text_check  # here, not at the top: its secret scanner imports loop_gate, which imports this module
    lines = (message or "").split("\n")
    rule = pr_text_check.ATTRIBUTION_RULE
    return [f"commit message line {index + 1}: {rule}: a co-author trailer naming a model, or a "
            "link to an agent session, does not belong in a commit message"
            for index in range(len(lines)) if pr_text_check.attribution_hit(pr_text_check.folded(lines, index))]


FIXED = "item.json may not change after reserve"


def rule_item_approval(paths, item):
    """The approval item.json holds is the sha256 of the project's approval.json as committed, when there is one."""
    path = os.path.join(paths["folder"], "project", "approval.json")
    committed, working = committed_file(paths["folder"], "project/approval.json"), working_file(path)
    if committed is None and working is None:
        return []
    if committed is None:
        return [f"item approval: {path} is not committed in the specs repo; a person approves and commits it."]
    found = []
    if working != committed:
        found.append(f"item approval: {path} has uncommitted changes. Restore it from the specs repo.")
    if hashlib.sha256(committed).hexdigest() != item["approval"]:
        found.append("item approval: item.json's approval is not the sha256 of the committed project/approval.json. "
                     "The project was approved again, or item.json was changed; park the item.")
    return found


def rule_project_approved(paths):
    """Rule 5: project/approval.json is there and every project file is as it hashed."""
    try:
        found = check_backlog.approval_findings(os.path.join(paths["folder"], "project"))
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the project folder or its approval.json cannot be read. Park the item."]
    return [f"project approval: project/{line}. A person approves and commits the folder; park the item."
            for line in found]


def approval_of(folder, label):
    """Return (the committed approval.json's bytes, its approved content, findings) for a layout-2 split or feature."""
    path = os.path.join(folder, "approval.json")
    committed, working = committed_file(folder, "approval.json"), working_file(path)
    if committed is None:
        return None, None, [f"item approval: {label}'s approval.json is not committed in the specs repo; a person "
                            "approves and commits it."]
    found = [f"item approval: {path} has uncommitted changes. Restore it from the specs repo."] \
        if working != committed else []
    return committed, gate_layout2.content_of(committed), found


def rule_item_approval2(folder, item):
    """Rule 5 for layout 2: item.json's split_content and feature_content are the approved content of the committed
    split and feature approval.json (what was approved, not who or when)."""
    found = []
    for scope, where, key in (("the split", os.path.dirname(folder), "split_content"), ("the feature", folder,
                                                                                         "feature_content")):
        _, content, more = approval_of(where, scope)
        found += more
        if content is not None and content != item[key]:
            found.append(f"item approval: item.json's {key} is not the approved content of {scope}'s committed "
                         "approval.json. It was approved again with other content, or item.json was changed; "
                         "park the feature.")
        elif content is None and not more:
            found.append(f"item approval: {scope}'s committed approval.json holds no files map. Park the feature.")
    return found


def rule_project_approved2(folder):
    """Rule 5 for layout 2: the split's documents and the feature's files are as they were approved."""
    found = []
    try:
        found += [f"split approval: {os.path.basename(os.path.dirname(folder))}/{line}. A person approves and commits "
                  "the split; park the feature." for line in check_backlog.approval_findings(os.path.dirname(folder))]
        own = on_chain.own_spec(folder)  # the run's own spec stage wrote spec.md: that one finding is no refusal
        found += [f"feature approval: {os.path.basename(folder)}/{line}. A person approves and commits the feature; "
                  "park it." for line in check_backlog.feature_approval_findings(folder)
                  if not (own and line == "spec.md was added after approval")]
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the split or feature folder or its approval.json cannot be read. Park the feature."]
    return found


def rule_project_lock2(repo, paths, folder, name, changed, head=None, unparked=False):
    """The project tests lock of a layout-2 split: a split that never had a lock and has no feature merged has nothing
    to judge; any other is judged as layout 1 judges its project lock (rule_project_lock), with the split as the
    project folder and the feature's name as `before`. A lock or a status that cannot be read refuses (CannotCheck)."""
    split = os.path.dirname(folder)
    try:
        untouched = gate_layout2.lock_untouched(split, paths["specs"])
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotCheck("the split's tests lock could not be looked up") from error
    if untouched:
        return []
    try:  # a status that cannot be read could hide a merged feature: not judged, so refused
        with records_looked.text(os.path.join(split, "status.json")) as handle:
            if not isinstance(json.load(handle), dict):
                raise ValueError("not an object")
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        raise CannotCheck(f"the status.json of the split {os.path.basename(split)} cannot be read: {error}") from error
    return rule_project_lock(repo, folder, name, changed, head, unparked)


def read_item2(folder):
    """Return a feature folder's item.json as a dict, None when it has none; a malformed one raises NotSet."""
    path = os.path.join(folder, loop_paths.ITEM)
    if not records_looked.there(path):
        return None
    try:
        with records_looked.text(path) as handle:
            return gate_layout2.parse_item(handle.read(), path, folder)
    except (OSError, ValueError) as error:
        raise loop_paths.NotSet(f"cannot read {path}: {error}") from error


def project_split(folder):
    """Say whether the split a feature folder sits in is a project split: it holds an approval.json, as committed or
    in the working tree (a single split never has one)."""
    split = os.path.dirname(folder)
    return records_looked.there(os.path.join(split, "approval.json")) \
        or committed_file(split, "approval.json") is not None


def item_of(folder, paths, history=None):
    """Return (item, findings): item mode is decided by the specs repo's history, never by the working file.

    A spec folder is an item when any commit ever added its item.json; the item is the first committed version, and a
    missing file, an edit, a second version or an approval that is not the committed approval.json is a finding.
    """
    if folder is None:
        return None, []
    layout2 = paths.get("layout") == 2
    try:
        if layout2:
            working = read_item2(folder)
        else:
            working = loop_paths.read_item(folder)
        versions = history.items_of(folder) if history is not None else []
        if not versions:
            if layout2 and project_split(folder):
                return None, [f"{FIXED}: {os.path.basename(folder)} has no committed {loop_paths.ITEM}, and its split "
                              "is a project split: the driver writes and commits it before the session starts."]
            if working is None:
                return None, []
            return None, [f"{FIXED}: {os.path.join(folder, loop_paths.ITEM)} was never committed by reserve."]
        text = versions[0].decode("utf-8", "replace")
        first = gate_layout2.parse_item(text, f"the first committed {loop_paths.ITEM}", folder) if layout2 \
            else loop_paths.parse_item(text, f"the first committed {loop_paths.ITEM}")
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error
    path, found = os.path.join(folder, loop_paths.ITEM), []
    now = working_file(path)
    if len(versions) > 1:
        found.append(f"{FIXED}: the specs repo holds {len(versions)} versions of it; the first committed one counts.")
    if now is None:
        found.append(f"{FIXED}: {path} is gone. Restore it from the specs repo.")
    elif now != versions[0]:
        found.append(f"{FIXED}: {path} differs from the first committed version. Restore it from the specs repo.")
    return first, found + (rule_item_approval2(folder, first) if layout2 else rule_item_approval(paths, first))
