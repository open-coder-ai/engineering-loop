"""The loop's files a cp, mv, ln, install, rsync or rm word reaches (as a file, a folder above it, or a glob), and the
loop's own file names in a production repo."""
import glob
import os
import re

import loop_paths

STATE_NAMES = ("status.json", "status.md", "approval.json", "tests-lock.json")
SETTINGS_NAMES = ("engineering-loop.md", ".production-key")
GLOB = re.compile(r"[*?[]|[@+!]\(")  # a glob, or an extglob (@(a|b), +(a), !(a))
BUILT = re.compile(r"\$|`")
SEQUENCE = re.compile(r"(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?|([A-Za-z])\.\.([A-Za-z])(?:\.\.(-?\d+))?")
GLOB_LIMIT = 1000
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


def sequence(inner):
    """Return the words a bash {a..b[..step]} sequence of numbers or letters makes, else None."""
    found = SEQUENCE.fullmatch(inner)
    if not found:
        return None
    numbers = found.group(1) is not None
    first, last = (int(found.group(1)), int(found.group(2))) if numbers else (ord(found.group(4)), ord(found.group(5)))
    step = abs(int(found.group(3) or found.group(6) or 1)) or 1
    values = range(first, last + 1, step) if first <= last else range(first, last - 1, -step)
    ends = (found.group(1), found.group(2))
    padded = numbers and any(re.match(r"-?0\d", end) for end in ends)  # {001..003} is 001 002 003, as bash writes it
    width = max(len(end) for end in ends) if padded else 0
    return [f"{value:0{width}d}" if numbers else chr(value) for value in values[:GLOB_LIMIT]]


def braces(word):
    """Return the words bash brace expansion makes of a word (comma lists and sequences, nested), at most GLOB_LIMIT."""
    for start, char in enumerate(word):
        if char != "{" or word[start - 1:start] == "$":
            continue
        depth, commas, end = 0, [], None
        for index in range(start, len(word)):
            depth += {"{": 1, "}": -1}.get(word[index], 0)
            if word[index] == "," and depth == 1:
                commas.append(index)
            if depth == 0:
                end = index
                break
        inner = word[start + 1:end] if end else ""
        parts = [word[a + 1:b] for a, b in zip([start, *commas], [*commas, end])] if end and commas else sequence(inner)
        if not end or parts is None:
            continue
        found = []
        for part in parts:
            found += braces(word[:start] + part + word[end + 1:])
            if len(found) >= GLOB_LIMIT:
                break
        return found[:GLOB_LIMIT]
    return [word]


def known_specs():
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


def named(word, folder):
    """Return the paths a word names from the folder: the word itself, and what a glob in it matches on disk now."""
    path = os.path.join(folder, os.path.expanduser(word))
    return [path] + (sorted(glob.glob(path))[:GLOB_LIMIT] if GLOB.search(word) else [])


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
