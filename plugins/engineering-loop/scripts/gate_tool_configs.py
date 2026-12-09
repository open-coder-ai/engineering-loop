"""The gate's commit-time refusal of a lint, formatter, type-checker or test-runner config change no plan task lists."""
import re

import check_tool_configs as tools
from gate_base import CannotCheck

HEADING = re.compile(r"^ {0,3}#{1,3}(?:[ \t]|$)")
FULL_LIST = re.compile(r"full\s*\((.*)\)", re.IGNORECASE | re.DOTALL)
NOTE = re.compile(r"\s*\([^()]*\)\s*$")


def split_top(text):
    """Split on commas outside parentheses."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(text):
        depth += (char == "(") - (char == ")" and depth > 0)
        if char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    return parts + [text[start:]]


def entries(text):
    """Return the file names in a sizing entry list; a note in parentheses and a 'full (a, b)' list are read."""
    found = []
    for part in split_top(text):
        part = part.strip()
        whole = FULL_LIST.fullmatch(part)
        if whole:
            found += entries(whole.group(1))
            continue
        while NOTE.search(part):
            part = NOTE.sub("", part)
        part = part.strip(" `")
        part = part.split()[0].strip(" `") if part.split() else ""
        if part:
            found.append(part)
    return found


def declared_files(plan_text):
    """Return every file entry the sizing blocks of all tasks in plan.md list; an unreadable block adds none."""
    found, inside = [], False
    for line in plan_text.splitlines():
        if HEADING.match(line):
            inside = re.match(r"^ {0,3}###[ \t]+T[0-9]+(?![0-9A-Za-z_])", line, re.IGNORECASE) is not None
        elif inside and "Sizing:" in line:
            facts = line.split("Sizing:", 1)[1].replace("->", "→").partition("→")[0].replace("[", "")
            for part in facts.split("·"):
                part = part.strip()
                if part.lower().startswith("files"):
                    rest = re.sub(r"^files\b\s*", "", part, flags=re.IGNORECASE)
                    rest = re.sub(r"^\d+\s*", "", rest).lstrip(":").strip()
                    found += entries(rest.rstrip("]"))
    return found


def merged_in(repo, tip, files, source):
    """Drop the changes a merge brings: a path is not this commit's own only when it equals the base tip's version.

    The test is the content at the base's current tip, never at a MERGE_HEAD commit, so a merge of an older base commit
    (or a forged MERGE_HEAD) cannot bring in a weaker config. A deletion is never dropped.
    """
    kept = []
    for entry in files:
        mine = tools.bytes_at_head(repo, source, entry[2])
        if mine is None or mine != tools.blob_at(repo, tip, entry[2]):
            kept.append(entry)
    return kept


def rule_tool_configs(repo, plan_text, merge=(), tip=None, tree=True):
    """Refuse a staged or working-tree change to a listed tool config file or section that no plan task lists.

    The index and the work tree are each judged against HEAD, so a change staged and then reverted in the tree is seen.
    With tree false (a commit of the index alone) only the index is judged: an unstaged edit is not in the commit.
    plan_text is the plan as committed. With a merge of the base in progress (merge, and the base's tip), a path equal
    to the base tip's version is not judged.
    """
    declared = declared_files(plan_text)
    refused, cannot = {}, []
    try:
        names, sections, skipped = tools.load_configs(tools.CONFIGS_FILE)
        notes = tools.declared_matcher(declared, repo)[1]
        for source in (None, tools.INDEX) if tree else (tools.INDEX,):
            files = tools.changes(repo, "HEAD", source)
            if source is None:
                files = tools.pair_moves(repo, "HEAD", files, lambda path: tools.listed(path, names, sections, skipped))
            if merge and tip:
                files = merged_in(repo, tip, [entry for entry in files if tools.listed(
                    entry[2], names, sections, skipped) or tools.listed(entry[1], names, sections, skipped)], source)
            found, unread, _ = tools.check(repo, "HEAD", source, files, declared, names, sections, skipped)
            refused.update({(path, what): None for path, what in found})
            cannot += unread
    except SystemExit as error:  # loop_md.stop: the list or git could not be read
        raise CannotCheck("the tool config check could not read its list or git") from error
    except (tools.CannotCheck, tools.NotChecked) as error:
        raise CannotCheck(str(error)) from error
    if cannot and not refused:
        raise CannotCheck("tool configs: " + "; ".join(dict.fromkeys(cannot[:5])))
    hint = "".join(f" (note: the plan entry {entry!r} names no file; write the file names)" for entry in notes[:3])
    return [f"tool configs: {path} {what}, and no task in plan.md lists it. Add it to a plan task, or leave it.{hint}"
            for path, what in refused]
