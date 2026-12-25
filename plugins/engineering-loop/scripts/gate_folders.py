"""The loop's files a cp, mv, ln, install, rsync or rm word reaches (as a file, a folder above it, or a glob), and the
loop's own file names in a production repo."""
import fnmatch
import itertools
import os
import re
import time

import loop_paths
import records_place
from gate_base_clock import CLOCK
from gate_braces import braces, sequence  # noqa: F401  (callers and tests read them here)

STATE_NAMES = ("status.json", "status.md", "approval.json", "tests-lock.json")
SETTINGS_NAMES = ("engineering-loop.md", ".production-key")
GLOB = re.compile(r"[*?[]|[@+!]\(")  # a glob, or an extglob (@(a|b), +(a), !(a))
BUILT = re.compile(r"\$|`")
MAGIC = re.compile(r"[*?[]")  # what glob itself reads as a glob
GLOB_LIMIT = 1000
APART, LONGEST = re.compile(r"[\s'\"=;|&()<>]"), 4096  # what ends a word before the folder's name, and its characters
NEAR = set()  # records folders this call is near, by look
LIST_SECONDS = 5  # the most one glob word may take to list, so that one word never takes the hook's time
UNDER = r"(?:(?:.*/)?specs/(?:[^/]+/)*)?"  # where the loop writes: the repo root, or under a specs folder at any depth
LOOP_FILE = re.compile(
    rf"{UNDER}(?:\.?engineering-loop\.md|\.production-key|tests-lock\.json|run-summary\.md)$"
    rf"|{UNDER}\d+-[^/]+/(?:spec\.md|plan\.md|verify\.md|run-summary\.md|tests-lock\.json|claim|item\.json|\.run/.*)$"
    rf"|{UNDER}project/(?:approval\.json|status\.json|status\.md)$"
    rf"|{UNDER}\.run/(?:progress\.md|run-log\.jsonl|handoff/.*)$"
    r"|specs/\d+-[^/]+/(?:feature\.md|preflight\.md|approval\.json|result\.json|handoff/.*)", re.IGNORECASE)


SPLIT_FILE = (r"(?:approval\.json|status\.json|status\.md|tests-lock\.json|project-verify\.md|split\.md|"
              r"engineering-loop\.md|brief\.md|rules\.md|decisions\.md|preflight\.md|human-checks\.md|design\.md)")
FEATURE_FILE = (r"(?:feature\.md|approval\.json|item\.json|spec\.md|plan\.md|verify\.md|run-summary\.md|"
                r"tests-lock\.json|result\.json|claim|\.run/.*)")


def layout2_pattern(projects, splits, features):
    """Return the pattern of a layout-2 project's own files, from its real folder names, else None: [project/][split]/
    a split file, or [split]/[feature]/a feature file, at the repo root or under a specs folder (UNDER). The layout has
    no marker in a path, so a name no split or feature of this project has (specs/api/status.json) is
    no loop file."""
    if not splits:
        return None
    def group(names):
        """Return an alternation of the names, escaped."""
        return "(?:" + "|".join(re.escape(name) for name in names) + ")"
    head = rf"{UNDER}(?:{group(projects)}/)?{group(splits)}/" if projects else rf"{UNDER}{group(splits)}/"
    tail = rf"(?:{SPLIT_FILE}" + (rf"|{group(features)}/{FEATURE_FILE})$" if features else ")$")
    return re.compile(head + tail, re.IGNORECASE)


def loop_file(name, projects=(), splits=(), features=()):
    """Say whether a repo path is one of the loop's own files, by case and with trailing dots and spaces dropped.

    With the names of a layout-2 project (its folder, its splits, its features) the files at [split]/ and
    [split]/[feature]/ count too."""
    plain = "/".join(part.rstrip(" .") or part for part in name.replace("\\", "/").split("/"))
    if LOOP_FILE.fullmatch(plain) is not None:
        return True
    pattern = layout2_pattern(projects, splits, features)
    return pattern is not None and pattern.fullmatch(plain) is not None


def holders(text):
    """Return the folders in front of each `.engineering-loop` a text names; the time grows with the text alone."""
    found, at = set(), text.find(records_place.FOLDER)
    while at >= 0:
        found.add(APART.split(text[max(at - LONGEST, 0):at])[-1])
        at = text.find(records_place.FOLDER, at + 1)
    return found


def look(folder, text=""):
    """Take note of records in a project a call runs in or names, by their id: a moved one is saved by its old path."""
    top = loop_paths.production_root(folder)
    spots = [records_place.main_root(top)] if top else []
    spots += [os.path.join(folder, os.path.expanduser(word)) for word in holders(text)]
    held = {records_place.id_of(place): place for place in {
        os.path.join(os.path.realpath(spot), records_place.FOLDER) for spot in spots}}
    held.pop("", None)
    if held:
        try:
            known = {entry.get("id") for entry in loop_paths.load()["projects"].values() if isinstance(entry, dict)}
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
            known = set(held)  # links that cannot be read: a folder with an id counts as the loop's
        NEAR.update(place for ident, place in held.items() if ident in known)


def known_specs():
    """Return every specs repo the person's settings and the environment name, as real paths, and those look found."""
    return sorted({*saved_specs(), *NEAR})


def saved_specs():
    """Return every specs repo the person's settings and the environment name, as real paths."""
    try:
        saved = loop_paths.load()
        named = [entry.get("specs") for entry in saved["projects"].values() if isinstance(entry, dict)]
        named.append(saved.get("default"))
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        named = []
    values = (os.environ.get(loop_paths.ENV_SPECS), *named)
    return sorted({os.path.realpath(os.path.expanduser(str(value))) for value in values if value})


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


class Unlisted(Exception):
    """A glob holds more names than the gate takes, or its time is up: it is not listed in part."""


class TooMany(Unlisted):
    """A glob holds more names than were asked for."""


def in_time(until):
    """Stop a listing when the word's own time or the hook's deadline is spent."""
    now = time.monotonic()
    if now >= until or CLOCK["deadline"] is not None and now >= CLOCK["deadline"]:
        raise Unlisted


def entries(folder, pattern, folders_only, until):
    """Return one folder's names that a glob's part matches, as glob does: hidden ones only for a part with a dot. The
    folder is closed before the walk goes deeper, so a word of many stars never runs out of open files."""
    found = []
    try:
        with os.scandir(folder or os.curdir) as listed:
            for number, entry in enumerate(listed):
                if not number % 256:
                    in_time(until)
                if (entry.name.startswith(".") and not pattern.startswith(".")) or not fnmatch.fnmatch(
                        entry.name, pattern):
                    continue
                if not folders_only or entry.is_dir():
                    found.append(entry.name)
    except OSError:
        pass
    return found


def walked(pattern, until, folders_only=False):
    """Yield what glob.glob(pattern) finds, one folder at a time, so the clock is read for each folder, also where it
    holds no match."""
    head, tail = os.path.split(pattern)
    if not MAGIC.search(pattern):
        if os.path.lexists(pattern) if tail else os.path.isdir(head):
            yield pattern
        return
    folders = walked(head, until, True) if head != pattern and MAGIC.search(head) else [head]
    for folder in folders:
        in_time(until)
        if MAGIC.search(tail):
            found = entries(folder, tail, folders_only, until)
        else:  # a plain part below a star
            there = os.path.lexists(os.path.join(folder, tail)) if tail else os.path.isdir(folder)
            found = [tail] if there else []
        for name in found:
            yield os.path.join(folder, name)


def listing(path, limit=None):
    """Return the sorted matches of a glob; raise TooMany past the limit (GLOB_LIMIT), Unlisted when time is up."""
    limit = GLOB_LIMIT if limit is None else limit
    found = list(itertools.islice(walked(path, time.monotonic() + LIST_SECONDS), limit + 1))
    if len(found) > limit:
        raise TooMany
    return sorted(found)


def folder_in_front(word, folder):
    """Return the folder in front of a glob word's first star, one higher for each .. after it that climbs past it."""
    word = os.path.expanduser(word)
    first = GLOB.search(word).start()
    front = os.path.dirname(os.path.join(folder, word[:first])) or os.curdir
    depth = lowest = 0
    for part in re.split(r"[/\\]+", word[first:]):
        depth += -1 if part == ".." else 0 if part in ("", ".") else 1
        lowest = min(lowest, depth)
    return os.path.normpath(os.path.join(front, *[os.pardir] * -lowest)) if lowest else front


def named(word, folder):
    """Return the paths a word names from the folder: the word itself, and what a glob in it matches on disk now.

    A glob that cannot be listed whole counts as the folder in front of its first star, never as no such file."""
    path = os.path.join(folder, os.path.expanduser(word))
    if not GLOB.search(word):
        return [path]
    try:
        return [path, *listing(path)]
    except Unlisted:
        return [path, folder_in_front(word, folder)]


def glob_start(word, folder, pattern=GLOB):
    """Return the literal start of a glob word (or, with BUILT, a word a substitution builds) as a path: a folder made
    real, then the start of a name; else None."""
    found = pattern.search(word)
    if not found:
        return None
    head = os.path.join(folder, os.path.expanduser(word[:found.start()]))
    return os.path.join(os.path.realpath(os.path.dirname(head)), os.path.basename(head))


def run_files(project, run):
    """Return the loop's own files a project folder holds: project/ state files, each spec folder's item.json,
    tests-lock.json and .run/run-log.jsonl, and during a run its engineering-loop.md and .production-key, looked at
    directly."""
    files = [os.path.join(project, "project", name) for name in STATE_NAMES]
    try:  # layout 2: the same files in each split folder, and each feature folder's own
        for _, folder in loop_paths.split_dirs({"folder": project}).items():
            files += [os.path.join(folder, name) for name in STATE_NAMES]
        for _, _, folder in loop_paths.feature_dirs({"folder": project}):
            files += [os.path.join(folder, "item.json"), os.path.join(folder, "tests-lock.json"),
                      os.path.join(folder, ".run", "run-log.jsonl")]
    except OSError:
        pass
    try:
        specs = [name for name in os.listdir(project) if re.match(r"\d+-", name)]
    except OSError:
        specs = []
    for name in specs:
        files += [os.path.join(project, name, "item.json"), os.path.join(project, name, "tests-lock.json"),
                  os.path.join(project, name, ".run", "run-log.jsonl")]
    files += [os.path.join(project, name) for name in SETTINGS_NAMES] if run else []
    return [os.path.normcase(os.path.realpath(path)) for path in files if os.path.lexists(path)]


def reaches(path, files):
    """Return the loop's files a path is, or holds as a folder above them."""
    real = os.path.normcase(os.path.realpath(path))
    return [file for file in files if file == real or file.startswith(real.rstrip(os.sep) + os.sep)]


def starts(prefix, files):
    """Return the loop's files whose path starts with a glob's literal start, so the glob may reach them."""
    return [file for file in files if file.startswith(os.path.normcase(prefix))]
