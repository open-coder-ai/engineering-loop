"""Say whether the loop knows a folder as a repo, and where a dry run or a folder-mode project holds one."""
import functools
import gate_unread
import glob
import interpreter
import json
import loop_paths
import os
import re
import subprocess
import unicodedata
import gate_trust
from gate_base import head_branch, tick


@functools.lru_cache(maxsize=None)
def known(folder):
    """Say whether the loop knows this folder as a production repo: a specs repo is named for it.

    What the specs repo holds does not matter: a project folder the loop cannot read keeps the repo known, so
    every rule that needs it refuses rather than falls silent. So does a repo git cannot answer for (stuck_repo).
    """
    try:
        return loop_paths.configured(folder) or gate_trust.saved_link(folder) or bool(stuck_repo(folder))
    except (OSError, subprocess.SubprocessError):
        return bool(stuck_repo(folder))


def shown(value):
    """Return a value as one visible line: every control and format character (bidi marks, soft hyphen, tags) and the
    line and paragraph separators written as escapes."""
    def escape(char):
        code = ord(char)
        if unicodedata.category(char) not in ("Cc", "Cf", "Zl", "Zp"):
            return char
        return "\\x%02x" % code if code < 256 else "\\u%04x" % code if code < 0x10000 else "\\U%08x" % code

    return "".join(escape(char) for char in str(value))


def stuck_repo(folder):
    """Return why git cannot answer for the repo a folder is in, naming the reason and the way out; '' when it can.

    The repo is the nearest .git entry from the folder up, as git finds it (GIT_DIR names it when set). Git refusing
    to read it makes known() true: the folder is judged as a loop repo, and a git or gh command there is refused.
    """
    top = os.path.realpath(folder)
    while not os.path.lexists(os.path.join(top, ".git")) and top != os.path.dirname(top):
        top = os.path.dirname(top)
    dot_git = os.path.join(top, ".git")
    if not os.path.lexists(dot_git):
        if not os.environ.get("GIT_DIR"):
            return ""
        top = os.path.realpath(folder)
    dot_git = os.environ.get("GIT_DIR") or dot_git
    try:
        code, _, error = loop_paths.run_git(top, "rev-parse", "--git-dir")
    except (OSError, subprocess.SubprocessError) as failure:
        code, error = 1, f"git cannot be run ({type(failure).__name__}: {failure})"
    if code == 0:
        return ""

    if os.path.isfile(dot_git):  # a .git file that cannot be read is not caught: the gate fails shut for every command
        with open(dot_git, encoding="utf-8", errors="replace") as handle:
            handle.read(4096)
    line = shown((error.splitlines() or ["git failed"])[0])
    return f"git cannot read the repo at {shown(dot_git)} ({line}); a person has to repair it or clone the repo again"


def stuck_refusal(why):
    """Return the refusal for a git or gh command in a folder whose repo git cannot read (stuck_repo)."""
    return (f"cannot check: {why}. Until then git and gh commands here are refused (the loop cannot tell which rules "
            "apply); everything else is judged as in a loop repo with an active project.")


DRY_RUN_RECORD = loop_paths.DRY_RUN_RECORD


def recorded_sandboxes():
    """Return the sandboxes dry_run.py start made, from its private record in the loop's home ({} when there is
    none or it cannot be read). The record is where the driver says what a sandbox is: a session cannot write the
    home, as it can the engineeringloop.* settings of a repo's own config, which therefore decide nothing here."""
    def read():
        """Return the real paths the record names."""
        try:
            with open(os.path.join(loop_paths.home(), DRY_RUN_RECORD), encoding="utf-8") as handle:
                found = json.load(handle)
        except (OSError, ValueError, loop_paths.NotSet):
            return []
        return [os.path.realpath(name) for name in found if isinstance(name, str) and name] \
            if isinstance(found, dict) else []
    cache = loop_paths.GIT_CACHE
    if cache is None:
        return read()
    return cache.setdefault(("dry-run record", loop_paths.home()), read())


def machine_linked():
    """Say whether the loop is in use on this machine: a saved link or default specs repo, the specs variable, a
    folder-mode or dry-run record, or an item session. A record that cannot be read counts as one."""
    if gate_unread.item_session() or os.environ.get(loop_paths.ENV_SPECS):
        return True
    try:
        saved = loop_paths.load()
        return bool(saved["projects"] or saved.get("default") or loop_paths.folder_records() or recorded_sandboxes())
    except (loop_paths.Unreadable, loop_paths.CannotCheck, OSError, ValueError):
        return True


SPLIT = re.compile(r"""[\s'"=;&|()<>,]+""")
REPO_OPTIONS = ("-C", "-R", "--repo", "--prefix", "--cwd", "--dir", "--directory", "--manifest-path", "--project",
                "--repository", "--git-dir", "--work-tree")
REPO_VARIABLES = ("GH_REPO", "GIT_DIR", "GIT_WORK_TREE")
BUILT_VALUE = re.compile(r"[$`*?\[]|\{[^{}\s]*(?:,|\.\.)?[^{}\s]*\}")
ASSIGNED = re.compile(rf"""\b(?:{"|".join(REPO_VARIABLES)})=["']?[^\s;&|"']*[$`]""")


def saved_repos():
    """Return (top folder, project key) of each repo the loop's home links."""
    try:
        return [(os.path.realpath(entry["root"]), key) for key, entry in loop_paths.load()["projects"].items()
                if isinstance(entry, dict) and isinstance(entry.get("root"), str) and entry["root"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def on_named_branch(folder):
    """Say whether the folder's checkout is on a loop/ or project/ branch, the names the loop gives its own."""
    try:
        return head_branch(folder).startswith(("loop/", "project/"))
    except Exception:  # noqa: BLE001 - no git or no repo here: the other checks of reached() answer
        return False


def target_built(words):
    """Say whether a command names the folder or repo it acts on by a value the gate cannot read."""
    for at, word in enumerate(words):
        flag, joined, value = word.partition("=")
        if flag not in REPO_OPTIONS:
            flag, joined, value = (word[:2], True, word[2:]) if word[:2] in ("-C", "-R") else (word, "", "")
        if flag in REPO_OPTIONS:
            value = value if joined and value else words[at + 1] if at + 1 < len(words) else ""
            if BUILT_VALUE.search(value):
                return True
    moves = words and re.match(r"(?:cd|pushd)(?:\$|$)", words[0])
    return bool(moves) and any(BUILT_VALUE.search(word) for word in words)


def reaches(seen, folders, saved):
    """Say whether a command line, run in a repo the loop does not know, names or may act on a linked one.

    seen holds (text, its commands' words) of the line and of each script it runs; folders, every folder a command of
    them runs in. A word that is a path into a linked repo, its OWNER/NAME, or a target the gate cannot read counts.
    """
    text = "\n".join([*(one for one, _ in seen), *(os.environ.get(name, "") for name in REPO_VARIABLES)])
    commands = [words for _, listed in seen for words in listed]
    if ASSIGNED.search(text) or any(target_built(words) for words in commands):
        return True
    plain = "\n".join([text, *(" ".join(words) for words in commands)]).lower()
    for _, key in saved:
        parts = key.lower().split("/")
        if not os.path.isabs(key) and len(parts) > 2 and re.search(
                rf"(?:(?<![\w.-])|(?<=-r)){re.escape('/'.join(parts[-2:]))}(?![\w-])", plain):
            return True
    swept = "-exec" in plain  # find runs a command in each folder under the one it names
    pieces = dict.fromkeys(piece for source in (text, *(word for words in commands for word in words))
                           for piece in SPLIT.split(source) if piece)
    for piece in pieces:
        tick()
        for word in (piece, piece[2:]) if piece.startswith("-") else (piece,):
            path = os.path.expandvars(os.path.expanduser(word))
            for folder in folders:
                try:
                    full = os.path.join(folder, path)
                    for place in (glob.glob(full) if any(mark in word for mark in "*?[") else []) or [full]:
                        real = os.path.realpath(place)
                        if any(loop_paths.inside(real, root) or swept and loop_paths.inside(root, real)
                               for root, _ in saved):
                            return True
                except (OSError, ValueError):
                    continue
    return False


def dry_run_sandbox(folder):
    """Return the sandbox folder when the folder is in one dry_run.py start made (its private record in the loop's
    home), else None. The repo's own engineeringloop.dryrun and .sandbox settings are not read: a session can write
    them, and a planted `sandbox=/` would widen what a dry run's push may reach."""
    real = os.path.realpath(folder)
    return next((place for place in recorded_sandboxes() if place != os.path.splitdrive(place)[0] + os.path.sep
                 and (real == place or real.startswith(place + os.sep))), None)


def inside(sandbox, url):
    """Say whether a remote's address is a folder on this machine inside the sandbox."""
    if re.match(r"^[\w+.-]+://", url) and not url.startswith("file://"):
        return False
    if re.match(r"^[^/\\]+@[^/]+:", url) or re.match(r"^[\w.-]+:[^/\\]", url):
        return False
    path = os.path.realpath(url[len("file://"):] if url.startswith("file://") else url)
    return (path + os.sep).startswith(os.path.realpath(sandbox) + os.sep)


def folder_root(where):
    """Return the recorded folder-mode folder a path is in (loop_paths.py set --folder), else None."""
    try:
        real = os.path.realpath(where)
        return next((top for top in loop_paths.folder_records() if loop_paths.inside(real, top)), None)
    except (OSError, loop_paths.CannotCheck):
        return None


def folder_projects(where):
    """Return the specs folder a recorded folder-mode project names (set --folder --specs-folder) when where is in the
    recorded folder or in that specs folder, else []: only a folder the person named holds the loop's state files."""
    try:
        real = os.path.realpath(where)
        return [os.path.realpath(entry["specs"]) for top, entry in loop_paths.folder_records().items()
                if isinstance(entry.get("specs"), str) and (loop_paths.inside(real, top)
                                                           or loop_paths.inside(real, entry["specs"]))]
    except (OSError, loop_paths.CannotCheck):
        return []


def folder_record_error():
    """Return why the folder-mode record cannot be read, naming the file and the repair, or '' when it can."""
    try:
        loop_paths.folder_records()
        return ""
    except loop_paths.CannotCheck as error:
        return (f"folder mode: {error}. Repair: ask a person to fix or delete {loop_paths.FOLDER_MODE} in the loop's "
                f"home and run `{interpreter.script_command(loop_paths.__file__, 'set --folder <folder>')}` again; "
                f"until then a write of a state file is "
                f"refused.")
