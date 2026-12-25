"""Name the records a reservation writes: the claim, the lock messages, the commit subjects."""
import datetime
import json
import os
import re
import sys
from loop_paths_files import NotSet, Unreadable
from loop_paths_layout import numbered
from loop_paths_say import Later, repair
from person_step_lock import waiting


TIME_FORM = "%Y-%m-%dT%H:%M:%SZ"

OWNER = re.compile(r"^\s*-\s*Production repo:\s*(.+?)\s*$", re.MULTILINE)

CLAIM = ".production-key"

RESERVATION = "claim"

SUBJECTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commit_subjects.json")


def subject(key, **values):
    """Return the Conventional Commit subject the data file (commit_subjects.json) gives for key."""
    with open(SUBJECTS, encoding="utf-8") as handle:
        table = json.load(handle)
    return table["prefix"] + table["text"][key].format(**values)


def utc_now(fraction=False):
    """Return the time as RFC 3339 UTC, 2026-12-11T02:20:00Z (to the microsecond with fraction, so it sorts as text)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.%fZ" if fraction else TIME_FORM)


def parse_utc(text):
    """Return an RFC 3339 time as an aware datetime (Python 3.9's fromisoformat reads no Z)."""
    return datetime.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)

IGNORE = ".gitignore"

WORKING = ".run/"

TOKEN = re.compile(r"^Reservation: (\S+)$", re.MULTILINE)


def origin_key(url):
    """Return host/path for an origin URL read exactly one way, or None when it reads two ways or none."""
    url = re.sub(r"^[\w+.-]+::", "", url.strip())
    scheme = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", url)
    url = url[scheme.end():] if scheme else url
    url = url.replace("\\", "/") if url.startswith("\\\\") else url  # a UNC path reads as git reads //server/share
    if url[:1] in ("/", "."):
        found = url  # a local path has no userinfo to read
    else:
        host = r"[A-Za-z0-9.-]+(?::\d+)?"
        scp = "" if scheme else r"|[A-Za-z0-9.-]+:"
        bare = re.match(rf"(?:{host}(?=[/?#]|$){scp})", url) and "@" not in re.split(r"[/?#]", url, maxsplit=1)[0]
        users = [m.end() for m in re.finditer("@", url) if re.match(rf"(?:{host}/{scp})", url[m.end():])]
        if bool(bare) == bool(users):
            return None
        found = url if bare else url[users[-1]:]
        found = found.replace(":", "/", 1) if users and not scheme else found
    return re.sub(r"\.git$", "", re.sub(r"[?#].*$", "", found).strip("/")).lower()


def folder_owner(settings):
    """Return the production key the folder's settings file names; None for no line, a placeholder or plain words."""
    try:
        with open(settings, encoding="utf-8") as handle:
            found = OWNER.search(handle.read())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise NotSet(f"cannot read {settings}: {error.strerror}") from error
    value = found.group(1).split("·")[0].strip().strip("`").rstrip("/") if found else ""
    return value if "/" in value and not value.startswith("[") and " " not in value else None


def read_text(path):
    """Return a file's UTF-8 text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def folder_claim(folder):
    """Return the production key the project folder was claimed for on first use, or None when it is unclaimed."""
    try:
        text = waiting(read_text, os.path.join(folder, CLAIM))  # Windows refuses it while a reserve replaces it
    except FileNotFoundError:
        return None
    except OSError as error:
        cause = error.__cause__ or error  # a refusal that outlasted the wait keeps the system's own words as its cause
        raise NotSet(f"cannot read {os.path.join(folder, CLAIM)}: {cause.strerror}") from error
    if text and not text.endswith("\n"):
        raise NotSet(f"{os.path.join(folder, CLAIM)} is cut short, so its owner is unknown; delete it and run again")
    return text.strip() or None


def same_repo(owner, key):
    """Say whether a settings file's production repo is this one: the key itself, or its trailing owner/name."""
    owner, key = owner.lower(), key.lower()
    return owner == key or key.endswith("/" + owner)


def saved_by_folder(saved, root):
    """Return the entry saved for this folder under an earlier key (an origin remote added since), or nothing."""
    return next((entry for entry in saved["projects"].values() if entry.get("root") == root), {})


DRY_RUN_RECORD = "dry-run-sandboxes.json"  # dry_run.py start's record of its sandboxes, in the loop's home


def dry_run_links(home):
    """Return {production repo: link} for the dry-run sandboxes the record in a loop home names: a session started by
    hand reads the person's loop home, where `start` keeps this record and no session can write, and the sandbox's
    specs repo is always its `specs` folder. {} when the record is absent or cannot be read (nothing is then set)."""
    try:
        with open(os.path.join(home, DRY_RUN_RECORD), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    links = {}
    for sandbox, entry in found.items() if isinstance(found, dict) else ():
        name = entry.get("project") if isinstance(entry, dict) else None
        if isinstance(name, str) and name and os.path.isdir(os.path.join(sandbox, "specs", ".git")):
            root = os.path.realpath(os.path.join(sandbox, "production"))
            links[root] = {"specs": os.path.join(sandbox, "specs"), "name": name, "root": root, "dry_run": True}
    return links

FOLDER_MODE = "folder-mode.json"

FOLDER_NOTICE = (
    "folder mode (best-effort): this folder is not under git. It does NOT refuse a change to your files when it is "
    "written: a change is found only when a snapshot is compared at a stage end, and a change made and put back in "
    "between is not seen. The session hook does refuse, as in git mode, a write to the loop's own state files "
    "(approval.json, status.json, tests-lock.json, item.json) and a delete of a folder that holds them, but only in "
    "the folder that `set --folder <folder> --specs-folder <specs>` names, and it reads no PowerShell; every guard "
    "that needs git (push, merge and commit rules, hooks) is absent.\n"
    "The snapshot store is files the writer of this folder may be able to write too, so it proves nothing until you "
    "keep the anchor.\n"
    "Keep the anchor: after each snapshot run `{head}`, copy the hash it "
    "prints somewhere the writer of this folder cannot write (a note on paper, another machine), and pass it to "
    "`loop_paths.py folder-check --folder {folder} --anchor <hash>`. With no anchor, or a wrong one, "
    "folder-check refuses: it exits 2.\n"
    "Limit: a snapshot labelled \"tests lock\" is only a label. The tests lock cannot tell one written by "
    "`check_tests_locked.py lock` from one taken by hand with `folder_backend.py snapshot --label`, so a copied spec "
    "folder whose lock and test were edited, then snapshotted with that label, verifies ok at the copy's path. "
    "The anchor does not catch it: the log was extended, not rewritten.")


class CannotCheck(Exception):
    """Folder mode could not check: one line, exit 2."""


def inside(path, top):
    """Say whether a real path is top or below it."""
    path, top = os.path.normcase(path), os.path.normcase(top)
    return path == top or path.startswith(top + os.sep)


def run_folder(run, args):
    """Run a folder-mode command; a refusal is one line and exit 2."""
    try:
        return run(args)
    except (CannotCheck, OSError) as error:
        message = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
        first = (message or "unknown").splitlines()[0]
        print(f"error: {first if first.startswith('cannot') else 'cannot check: ' + first}", file=sys.stderr)
        return 2


class Failed(Exception):
    """A reservation could not be completed; the message says what happened."""


def lock_busy(error):
    """True when an exclusive create met a held lock; Windows raises PermissionError for one being deleted."""
    return isinstance(error, FileExistsError) or (os.name == "nt" and isinstance(error, PermissionError))


def lock_message(path, error, held):
    """Return the held message, or, when the last try was refused permission and no lock file is there, say that."""
    if isinstance(error, PermissionError) and not os.path.lexists(path):
        return (f"{path} cannot be created: permission denied ({error.strerror}) on every try, and no lock file is "
                "there; check who may write that folder, or what holds it open")
    return held


def taken_numbers(paths):
    """Return the spec numbers in use in the project folder."""
    return {found for found, _ in numbered(paths["folder"])}


def write_claim(paths, name, token):
    """Write the claim file that says whose reservation the spec folder is, with this reservation's own token."""
    path = os.path.join(paths["folder"], name, RESERVATION)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"Reserved: production repo {paths['key']}, branch loop/{name}\nReservation: {token}\n")
    return path


def is_mine(paths, name, token):
    """Say whether the spec folder holds this reservation's token, and not another run's."""
    try:
        with open(os.path.join(paths["folder"], name, RESERVATION), encoding="utf-8") as handle:
            found = TOKEN.search(handle.read())
    except OSError:
        return False
    return bool(found) and found.group(1) == token


def unreadable(what):
    """Refuse unreadable links; the repair is written when read (it starts a process, and the gate reads them first)."""
    return Unreadable(Later(lambda: f"{what}; {repair()}"))


def read_links(home):
    """Return the person's saved links from production repos to specs repos: what repos.json holds, and no more."""
    path = os.path.join(home, "repos.json")
    if not os.path.exists(path):
        return {"projects": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError) as error:
        raise unreadable(f"cannot read the saved links {path} ({error})") from error
    if not isinstance(saved, dict):
        raise unreadable(f"the saved links {path} hold no object")
    saved.setdefault("projects", {})
    entries = saved["projects"]
    if not isinstance(entries, dict) or not all(isinstance(entry, dict) for entry in entries.values()) \
            or not isinstance(saved.get("default", ""), str):
        raise unreadable(f"the saved links {path} are not the shape loop_paths.py writes")
    return saved


def linked(home):
    """Return the saved links, then each dry-run sandbox's (dry_run_links) where none is saved for its repo."""
    saved = read_links(home)
    for root, link in dry_run_links(home).items():
        if not saved_by_folder(saved, root):
            saved["projects"].setdefault(root, link)
    return saved


def sandbox_held(home, record, key, spec_dir):
    """Return what a dry run's own loop home records under a key for a spec folder of its specs repo, else None."""
    real = os.path.realpath(spec_dir)
    for link in dry_run_links(home).values():
        path = os.path.join(os.path.dirname(link["specs"]), "loop-home", record)
        if real.startswith(os.path.realpath(link["specs"]) + os.sep) and os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                return json.load(handle).get(key, {}).get(real)
    return None
