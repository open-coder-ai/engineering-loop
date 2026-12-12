"""Scope and report helpers for check_backlog.py: split and feature documents, the check report."""
import errno
import json
import os
import re

import loop_paths
from loop_md import read_text, stop, write_atomic
from check_backlog_text import folder_of, shown


SPLIT_FILES = ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md")  # layout 2: no backlog.md


NOT_AN_AGENT = ("", "0", "false", "no", "off")


class Entry:
    """A DirEntry listed through a folder's descriptor, with the path it has under the walk's top folder."""

    def __init__(self, entry, path):
        self.entry, self.name, self.path = entry, entry.name, path

    def __getattr__(self, name):
        return getattr(self.entry, name)


def descended(parent, entry):
    """Return the descriptor of a folder opened inside the parent's, never through a link; stop if it was swapped."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        return os.open(entry.name, flags, dir_fd=parent)
    except OSError as error:
        why = "it changed while it was read" if error.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT) \
            else error.strerror
        stop(f"cannot check {shown(entry.path)}: {why}")


def split_refusal(folder):
    """Return why a folder cannot be checked or approved as a project split, else None."""
    try:
        kind = loop_paths.split_kind(folder)
    except loop_paths.NotSet as error:
        return str(error)
    if kind != "project":
        return f"{loop_paths.SPLIT_FILE}: a {kind} split holds no project documents and takes no approval"
    return None


def split_documents(folder):
    """Return ({file name: text}, the names of the split documents that are missing)."""
    missing = [name for name in SPLIT_FILES if not os.path.isfile(os.path.join(folder, name))]
    return ({} if missing else {name: read_text(os.path.join(folder, name)) for name in SPLIT_FILES}), missing


def spec_findings(folder, name):
    """Return the finding for a spec.md that is empty: the person approves it, so an empty one is not approved."""
    spec = os.path.join(folder, "spec.md")
    if os.path.isfile(spec) and not read_text(spec).strip():
        return [f"feature {name}: spec.md is empty: write the spec or remove the file"]
    return []


def check_feature(folder):
    """Return findings for one feature: its split must be a project split with its documents, and its spec not empty."""
    split = os.path.dirname(folder)
    why = split_refusal(split)
    if why:
        return [why]
    name, path = os.path.basename(folder), os.path.join(folder, loop_paths.FEATURE_FILE)
    empty = [f"feature {name}: {loop_paths.FEATURE_FILE} is empty"] if os.path.isfile(path) and not read_text(
        path).strip() else []
    return [f"split {os.path.basename(split)}: {each} is missing; a feature is read against it"
            for each in split_documents(split)[1]] + empty + spec_findings(folder, name)


def report(count, findings, folder):
    """Print the check's verdict and return its exit code."""
    if findings:
        print(f"check_backlog: fail ({len(findings)} finding(s), {count} item(s) in backlog.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: pass ({count} item(s), the safety checks pass; the reviewers read the rest) in {folder}")
    return 0


LEGACY = re.compile(r"^legacy:[ \t]*yes[ \t]*$", re.MULTILINE | re.IGNORECASE)


def legacy_refusal(scope, folder):
    """Return why a migrated layout-1 split (split.md says 'legacy: yes') is not approved or verified, or None."""
    split = folder if scope == "split" else os.path.dirname(folder) if scope == "feature" else None
    if split and LEGACY.search(read_text(os.path.join(split, loop_paths.SPLIT_FILE))):
        return (f"{split} is a project finished in layout 1 and migrated as it was (split.md says 'legacy: yes'); "
                "it is a record, never approved again and never run again")
    return None


def scope_of(path):
    """Return ('split'|'feature'|'legacy', folder): split.md or feature.md decides; else a layout-1 folder."""
    full = os.path.abspath(path)
    if os.path.isfile(os.path.join(full, loop_paths.SPLIT_FILE)):
        return "split", full
    if os.path.isfile(os.path.join(full, loop_paths.FEATURE_FILE)) \
            and os.path.isfile(os.path.join(os.path.dirname(full), loop_paths.SPLIT_FILE)):
        return "feature", full
    return "legacy", folder_of(path)


def report_layout2(count, findings, path, scope):
    """Print the verdict of a split or feature check and return its exit code."""
    if findings:
        print(f"check_backlog: fail ({len(findings)} finding(s), {count} feature(s) in the split)" if scope == "split"
              else f"check_backlog: fail ({len(findings)} finding(s) in the feature)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: pass ({count} feature(s), the safety checks pass; the reviewers read the rest) in {path}"
          if scope == "split" else f"check_backlog: pass (feature {os.path.basename(path)}) in {path}")
    return 0


def agent_signal():
    """Return the first marker of an agent's shell, as Chock reads it, or None in a person's own terminal."""
    env = os.environ
    if env.get("CHOCK_AGENT_COMMIT", "").strip().lower() not in NOT_AN_AGENT:
        return "CHOCK_AGENT_COMMIT"
    if env.get("CLAUDECODE") == "1":
        return "CLAUDECODE=1"
    if env.get("AI_AGENT", "").strip():
        return "AI_AGENT"
    return None


GUARD_LABEL = re.compile(  # the whole line: a list marker, the label, a separator or none, one value word, nothing else
    r"^[ \t]*[-*+>#]*[ \t]*guard[\s_-]*scan(?:[\s_-]*required)?[ \t]*[:=]?[ \t]*"
    r"(?:[\[`]*(?:report|enforce|off|yes|no)[\]`]*|\[(?:report \| enforce \| off|yes \| no)\])[ \t]*$", re.IGNORECASE)
GUARD_EXACT = re.compile(r"^[ \t]*-[ \t]*Guard scan(?: required)?:")


def guard_scan_findings(preflight):
    """Return a finding for each line that is only a guard scan label and one value but not in the accepted form.

    The driver reads only '- Guard scan: ...' and '- Guard scan required: ...', so a near miss would silently leave the
    scan on its default. A line with any other words is prose and passes.
    """
    return [f"preflight.md: '{line.strip()[:80]}' looks like a Guard scan line but is not written as "
            "'- Guard scan: report | enforce | off' or '- Guard scan required: yes | no'"
            for line in preflight.splitlines() if GUARD_LABEL.match(line) and not GUARD_EXACT.match(line)]


def settings_text(settings, lines):
    """Return the settings file's text with each line set, replacing a line with the same label or appending."""
    text = read_text(settings) if os.path.isfile(settings) else "# engineering-loop.md: settings\n"
    for label, value in lines:
        line = f"- {label}: {value}"
        pattern = re.compile(rf"^-\s*{re.escape(label)}:.*$", re.MULTILINE)
        text = pattern.sub(lambda _: line, text, count=1) if pattern.search(text) \
            else text.rstrip("\n") + "\n" + line + "\n"
    return text


def write_record(target, record):
    """Write an approval record: the file is made first, then replaced whole."""
    if not os.path.exists(target):
        open(target, "a", encoding="utf-8").close()
    write_atomic(target, json.dumps(record, indent=2) + "\n")


def stamp():
    """Return the time an approval is written, as RFC 3339 UTC, to the second."""
    return loop_paths.utc_now()


def open_amendment(folder):
    """Say whether the split's status.json (in the split folder, where project_run reads it) holds an open amendment."""
    try:
        with open(os.path.join(folder, "status.json"), encoding="utf-8") as handle:
            return isinstance(json.load(handle).get("amending"), dict)
    except (OSError, ValueError, AttributeError):
        return False


def refused_approval(findings):
    """Print the refusal for approve's findings and return 1, or return 0 when there are none."""
    if findings:
        print("REFUSED: " + "; ".join(findings))
    return 1 if findings else 0
