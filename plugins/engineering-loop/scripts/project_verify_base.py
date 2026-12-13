"""The record check's base: its constants, errors, git and file readers, and the table cell helpers."""
import hashlib
import json
import os
import re
import subprocess
import unicodedata

import folder_specs_verify
import loop_paths
from loop_md import section, table_rows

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


def folder_mode(repo):
    """Say whether the production folder is a folder-mode project (a plain folder, no git) that loop_paths recorded.

    A folder inside a git work tree is never one: its records file is not read, so a corrupt one cannot break its check.
    """
    if git_out(repo, "rev-parse", "--is-inside-work-tree") == "true":
        return False
    try:
        return os.path.realpath(os.path.expanduser(repo)) in loop_paths.folder_records()
    except loop_paths.CannotCheck as error:
        raise CannotCheck(str(error)) from error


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


def plain(value):
    """Return text a table cell shows as written on GitHub: a backslash and a '<' are escaped, so no tag is read."""
    return str(value or "").replace("\\", "\\\\").replace("<", "\\<")


def git_out(folder, *args):
    """Return git's stdout for a command run in the specs repo, or None when it fails."""
    try:
        done = loop_paths.run_in(folder, args, capture_output=True, check=False, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return None  # a refused config is a clean refusal, never a crash
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def is_committed(folder, relative):
    """Return True when the file on disk has the blob git holds at HEAD, however its line endings are checked out."""
    plain = folder_specs_verify.committed(folder, relative)  # a plain specs folder: the newest snapshot, not git
    if plain is not None:
        return plain
    kept = git_out(folder, "rev-parse", f"HEAD:./{relative}")
    path = os.path.join(folder, relative)
    if kept is None or not os.path.isfile(path):
        return False
    return kept == git_out(folder, "hash-object", "--path", relative, "--", relative)
