"""Keep the rules read and what each session was asked, in the loop's own home, never in the repository."""
import hashlib
import json
import os
import time

from gate_base_files import replace_waiting

KEEP_SECONDS = 7 * 24 * 3600
FOLDERS = ("rules-sessions", "rules-cache")
PATTERN_FILES = ("project_rules.json", "project_rules.py", "project_rules_match.py", "project_rules_md.py")


def home():
    """Return the loop's home, as loop_paths.home does, without loading it."""
    return os.environ.get("ENGINEERING_LOOP_HOME") or os.path.join(os.path.expanduser("~"), ".engineering-loop")


def place(folder, name):
    """Return the file kept for a session or a repository."""
    return os.path.join(home(), folder, hashlib.sha256(name.encode("utf-8", "replace")).hexdigest()[:24] + ".json")


def load(path):
    """Return a kept record, or an empty one."""
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def save(path, record):
    """Write a record whole; a new one first removes those not touched for seven days."""
    if not os.path.exists(path):
        prune()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = f"{path}.{os.getpid()}"
    with open(part, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
    replace_waiting(part, path)


def prune():
    """Remove the records older than seven days."""
    for folder in FOLDERS:
        try:
            with os.scandir(os.path.join(home(), folder)) as entries:
                for entry in entries:
                    if time.time() - entry.stat().st_mtime > KEEP_SECONDS:
                        os.remove(entry.path)
        except OSError:
            pass


def commit_key(commit):
    """Return what the rules read depend on: the commit they are read at, and the patterns' own files."""
    held = commit.git("rev-parse", "--verify", "--quiet", commit.ref).decode("ascii", "replace")
    here = os.path.dirname(os.path.abspath(__file__))
    stamps = [str(os.stat(os.path.join(here, name)).st_mtime_ns) for name in PATTERN_FILES]
    return " ".join([held.strip(), commit.ref, str(commit.branch), *stamps])


def holds_rule_files(commit):
    """Say whether the commit has any of the files rules are read from."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), PATTERN_FILES[0]), encoding="utf-8") as handle:
        wanted = json.load(handle)["files"]
    below = {f".github/{name}" for name in wanted["github"]}
    return any(row[3].lower() in wanted["root"] for row in commit.listing()) or any(
        row[3].lower() in below for row in commit.listing(".github/"))


def rules(root):
    """Return the rules of a repository, read again only when a commit they can come from has changed.

    A repository with none of the rule files leaves no record.
    """
    import project_rules_git as source
    path = place("rules-cache", root)
    try:
        commit = source.Commit(root)
        key = commit_key(commit)
        kept = load(path)
        if kept.get("key") == key:
            os.utime(path)
            return kept["rules"]
        if not holds_rule_files(commit):
            return []
    except source.Unreadable:
        return []
    import project_rules
    found = project_rules.find(root)
    save(path, {"key": key, "rules": found})
    return found
