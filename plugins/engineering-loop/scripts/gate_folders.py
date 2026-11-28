"""The loop's files a cp, mv, ln, install, rsync or rm word reaches (as a file, a folder above it, or a glob), and the
loop's own file names in a production repo."""
import glob
import os
import re

STATE_NAMES = ("status.json", "status.md", "approval.json", "tests-lock.json")
SETTINGS_NAMES = ("engineering-loop.md", ".production-key")
GLOB = re.compile(r"[*?[]")
GLOB_LIMIT = 1000
UNDER = r"(?:(?:.*/)?specs/(?:[^/]+/)*)?"  # where the loop writes: the repo root, or under a specs folder at any depth
LOOP_FILE = re.compile(
    rf"{UNDER}(?:\.?engineering-loop\.md|\.production-key|tests-lock\.json|run-summary\.md)$"
    rf"|{UNDER}\d+-[^/]+/(?:spec\.md|plan\.md|verify\.md|run-summary\.md|tests-lock\.json|claim|item\.json|\.run/.*)$"
    rf"|{UNDER}project/(?:approval\.json|status\.json|status\.md)$"
    rf"|{UNDER}\.run/(?:progress\.md|run-log\.jsonl|handoff/.*)$"
    r"|specs/\d+-[^/]+/.*", re.IGNORECASE)


def loop_file(name):
    """Say whether a repo path is one of the loop's own files, by case and with trailing dots and spaces dropped."""
    plain = "/".join(part.rstrip(" .") or part for part in name.replace("\\", "/").split("/"))
    return LOOP_FILE.fullmatch(plain) is not None


def words_of(args):
    """Return every word a cp, mv, ln, install, rsync or rm may write or take away, with no option grammar: each word,
    the value after an =, and each tail of a combined short flag (-vtDIR gives tDIR, DIR)."""
    found = []
    for word in args:
        found.append(word)
        if word.startswith("-") and "=" in word:
            found.append(word.split("=", 1)[1])
        elif word.startswith("-") and not word.startswith("--"):
            found += [word[index:] for index in range(2, len(word))]
    return [word for word in dict.fromkeys(found) if word and word != "--"]


def named(word, folder):
    """Return the paths a word names from the folder: the word itself, and what a glob in it matches on disk now."""
    path = os.path.join(folder, os.path.expanduser(word))
    return [path] + (sorted(glob.glob(path))[:GLOB_LIMIT] if GLOB.search(word) else [])


def glob_start(word, folder):
    """Return the literal start of a glob word as a path (a folder made real, then the start of a name), else None."""
    found = GLOB.search(word)
    if not found:
        return None
    head = os.path.join(folder, os.path.expanduser(word[:found.start()]))
    return os.path.join(os.path.realpath(os.path.dirname(head)), os.path.basename(head))


def run_files(project, run):
    """Return the loop's own files a project folder holds: project/ state files, each spec folder's item.json and
    .run/run-log.jsonl, and during a run its engineering-loop.md and .production-key, looked at directly."""
    files = [os.path.join(project, "project", name) for name in STATE_NAMES]
    try:
        specs = [name for name in os.listdir(project) if re.match(r"\d+-", name)]
    except OSError:
        specs = []
    for name in specs:
        files += [os.path.join(project, name, "item.json"), os.path.join(project, name, ".run", "run-log.jsonl")]
    files += [os.path.join(project, name) for name in SETTINGS_NAMES] if run else []
    return [os.path.normcase(os.path.realpath(path)) for path in files if os.path.lexists(path)]


def reaches(path, files):
    """Return the loop's files a path is, or holds as a folder above them."""
    real = os.path.normcase(os.path.realpath(path))
    return [file for file in files if file == real or file.startswith(real.rstrip(os.sep) + os.sep)]


def starts(prefix, files):
    """Return the loop's files whose path starts with a glob's literal start, so the glob may reach them."""
    return [file for file in files if file.startswith(os.path.normcase(prefix))]
