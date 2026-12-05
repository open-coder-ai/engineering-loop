"""Gate rules for specs layout 2 and for the per-line grant folder: what a feature session may reach and write.

Layout 2 puts a project's files at [project]/[split]/ and [project]/[split]/[feature]/ (loop_paths). A feature session
works in its own checkout and its own feature folder; these rules keep it there. The grant folder holds the person's
one-use grants (person_step.GRANT_DIR): no command or file tool reads or writes it. Best effort, as the gate is
(gate-layers.md): a path built at run time, or a file read by the Read tool, is not seen.
"""
import glob
import hashlib
import json
import os
import re
import tempfile

import gate_config
import gate_folders
import gate_trust
import loop_paths
import person_step

WORK = "work"  # <loop home>/work/<project>/<feature>/: a feature session's own checkout
STATE = ("status.json", "status.md", "approval.json", "tests-lock.json")
FEATURE_STATE = ("item.json", "approval.json", "tests-lock.json")
SPLIT_SETTINGS = "engineering-loop.md"
OTHER_FILES = ("result.json", "plan.md", "verify.md", "spec.md", "feature.md", "claim")  # a feature's, named on top
GRANT_REFUSAL = ("loop settings: {place} holds the grants a person gives at the app's permission prompt, one file for "
                 "each command line; only the plugin's hook writes them and only the step that was allowed reads "
                 "one, no session does ({how}).")
REACH_REFUSAL = ("a feature session works only in its own checkout: {word} is in {other}, another feature's work "
                 "folder under {work} ({how}).")
GLOB = re.compile(r"[*?\[]")
BUILT = re.compile(r"\$|`")


def same(first, second):
    """Say whether two resolved paths are one, as the file system matches them."""
    return os.path.normcase(first) == os.path.normcase(second)


def inside(path, folder):
    """Say whether a resolved path is the folder or in it."""
    path, folder = os.path.normcase(path), os.path.normcase(folder).rstrip(os.sep)
    return path == folder or path.startswith(folder + os.sep)


def grant_folder():
    """Return the resolved path of the folder of per-line grants, where the steps read them (person_step.home)."""
    return os.path.realpath(os.path.join(person_step.home(), person_step.GRANT_DIR))


def in_grants(path):
    """Say whether a resolved path is the grant folder or a file or folder in it."""
    return inside(path, grant_folder())


def grant_refusal(path, how):
    """Return the refusal for a write to the grant folder or a file in it, as a list."""
    return [GRANT_REFUSAL.format(place=person_step.GRANT_DIR + "/", how=how)] if in_grants(path) else []


def grant_ids():
    """Return the (device, inode) of each file in the grant folder, to catch a hard link to one."""
    found = set()
    try:
        for name in os.listdir(grant_folder()):
            stat = os.stat(os.path.join(grant_folder(), name))
            found.add((stat.st_dev, stat.st_ino))
    except OSError:
        pass
    return found


def quoted(text):
    """Return the quoted strings and bare words of a command text, a string read again for what it holds."""
    found, pending = [], [text]
    while pending and len(found) < 2000:
        for single, double, bare in gate_trust.WORD.findall(pending.pop()):
            word = (single or double or bare).strip()
            if single or double:
                pending.append(word)
            if word and len(word) < 4096 and "\0" not in word:
                found.append(word.lstrip("+<>|&").strip())
    return list(dict.fromkeys(found))


GLOB_LIMIT = 20000  # matches of one glob read; past it a glob is judged by where it starts, not by what it found


def names_of(word, folder, over=None):
    """Return the resolved paths a word may name from a folder: itself, and what a glob in it matches on disk now.

    A glob with more than GLOB_LIMIT matches is never judged from some of them: the folder it starts in (its literal
    part) is added to `over` when that list is given, for the caller to judge.
    """
    path = os.path.join(folder, os.path.expanduser(word))
    found = [os.path.realpath(path)]
    if GLOB.search(word):
        matches = []
        for match in glob.iglob(path):
            if len(matches) >= GLOB_LIMIT:
                start = GLOB.split(path)[0].rpartition(os.sep)[0] or os.sep
                if over is not None:
                    over.append(os.path.realpath(start))
                matches = []  # never judged from some of them: the file system's order would decide
                break
            matches.append(match)
        found += [os.path.realpath(match) for match in sorted(matches)]
    return found


def anchors():
    """Return the resolved places the rules guard that a glob too large to read may reach: the loop's homes, the grant
    folder, the folder of feature checkouts and the specs repos."""
    return [*homes(), grant_folder(), work_folder(), *gate_folders.known_specs()]


def spelled(part):
    """Return the paths a word may spell besides itself: a file:// URL's path, an @path of curl's -d, -F and -T."""
    found = []
    for form in dict.fromkeys([part, re.sub(r"^file://(?:localhost)?", "", part, flags=re.IGNORECASE)]):
        form = form.lstrip("@")
        found += [form, form.split(";")[0].split(",")[0]]
    return [word for word in dict.fromkeys(found) if word]


def words_reaching(tokens, text, folder, wanted, built=None, unbounded_ok=False, skip=None, contains=(), covered=()):
    """Return the words of a simple command (its tokens, and what is quoted in its text) that name a path wanted takes.

    wanted(path) is asked of every resolved path a word names, a glob's matches on disk included. A word a variable
    or a substitution builds cannot be resolved; it counts when `built` (a pattern) finds the place it would go in it.
    A glob with more than GLOB_LIMIT matches counts when the folder it starts in is, or holds, a guarded place
    (anchors), unless the command only looks at names (unbounded_ok) or skip(that folder) says it is not a risk.
    A word is read with $PWD as the command's folder, and counts when its text holds one of `contains` (a protected
    path written inside a longer word, or after a variable). A word in `covered` is judged elsewhere, where its own
    command runs, and is left out here.
    """
    hit = []
    for word in dict.fromkeys([*tokens, *quoted(text)]):
        if word in covered:
            continue
        fused = [word[2:]] if re.match(r"-[A-Za-z]", word) and len(word) > 2 else []  # -o/path, -C/path
        for part in dict.fromkeys([word, *([word.partition("=")[2]] if "=" in word else []), *fused]):
            for form in spelled(part):
                if "\0" in form:
                    continue
                form = re.sub(r"\$(?:PWD\b|\{PWD\})", lambda _: os.path.realpath(folder), form)
                if any(place in form for place in contains):
                    hit.append(part)
                elif BUILT.search(form):
                    if built is not None and built.search(form):
                        hit.append(part)
                    continue
                over = []
                if any(wanted(path) for path in names_of(form, folder, over)):
                    hit.append(part)
                elif over and not unbounded_ok and not (skip and skip(over[0])) \
                        and any(inside(place, over[0]) or inside(over[0], place) for place in anchors()):
                    hit.append(part)
    return list(dict.fromkeys(hit))


def names_only(tokens):
    """Say whether a simple command only looks at names (cd, ls...), or is a whole command line (no one command)."""
    return not tokens or program_of(tokens) in SAFE_HOME_PROGRAMS


def program_of(tokens):
    """Return the lower-cased program name of a simple command, without its folder or .exe."""
    return re.sub(r"\.exe$", "", re.split(r"[/\\]", tokens[0])[-1].lower()) if tokens else ""


def grant_words(tokens, text, folder, how="a command", covered=()):
    """Return the refusal for a simple command whose words name the grant folder or a file in it."""
    named = re.compile(rf"(?:^|[/\\]){re.escape(person_step.GRANT_DIR)}(?:[/\\]|$)", re.IGNORECASE)
    hit = words_reaching(tokens, text, folder, in_grants, named, unbounded_ok=names_only(tokens),
                         contains=[grant_folder()], skip=lambda path: inside(path, work_folder()), covered=covered)
    return [GRANT_REFUSAL.format(place=word, how=how) for word in hit[:1]]


def own_root(start=None):
    """Return the production repo a feature session works in: the app's project folder, else where it began."""
    place = os.environ.get("CLAUDE_PROJECT_DIR") or start
    return loop_paths.production_root(place) if place and os.path.isdir(place) else None


def work_folder():
    """Return the resolved folder the loop keeps its feature checkouts in."""
    return os.path.realpath(os.path.join(loop_paths.home(), WORK))


def reach_findings(tokens, text, folder, own, how="a command", covered=()):
    """Return the refusal for a simple command that runs in, or whose words name, another feature's work checkout.

    own is the session's own checkout (the repo of its CLAUDE_PROJECT_DIR). Any path in the work folder that is not in
    own is another's, and so is the work folder or a project's folder in it: a glob or a remover there would reach every
    checkout. A folder beside the session's checkout that is no checkout (../lib) is an ordinary path.
    """
    work = work_folder()
    if not own or not os.path.isdir(work):
        return []
    mine = os.path.realpath(own)

    def other(path):
        """Say whether a resolved path is the work folder, a project's folder in it (they hold every checkout), or in a
        checkout of another feature (a folder two below the work folder that is a git repository), not the session's."""
        if not inside(path, work) or inside(path, mine):
            return False
        below = os.path.relpath(path, work).split(os.sep)
        return len(below) < 2 or below == ["."] or os.path.lexists(os.path.join(work, below[0], below[1], ".git"))
    place = os.path.realpath(folder)
    found = [REACH_REFUSAL.format(word="the command's folder", other=place, work=work, how=how)] \
        if other(place) else []
    hit = words_reaching(tokens, text, folder, other, unbounded_ok=names_only(tokens),
                         skip=lambda path: inside(path, mine), covered=covered)
    return found + [REACH_REFUSAL.format(word=word, other=names_of(word, folder)[0], work=work, how=how)
                    for word in hit[:1]]


def is_layout2(project):
    """Say whether a project folder of a specs repo carries the layout-2 marker."""
    return os.path.isfile(os.path.join(project, loop_paths.LAYOUT))


def parts_of(path, project):
    """Return the folders and file a path is below the project folder (casefolded), or None when it is not below it."""
    relative = os.path.relpath(path, project)
    return None if relative == "." or relative == ".." or relative.startswith(".." + os.sep) \
        else [part.casefold() for part in relative.split(os.sep)]


def state_file(path, project, name=None):
    """Say whether a path is one of the loop's own state files in a layout-2 project: the status, approval and tests
    lock files of a split, the item.json, approval.json and tests-lock.json of a feature, its .run/run-log.jsonl.

    Any folder under the project folder counts as a split, and any folder in it as a feature, so a split or feature
    that is not there yet is guarded too.
    """
    parts = parts_of(path, project) if is_layout2(project) else None
    if not parts:
        return False
    name = (name or parts[-1]).casefold()
    if len(parts) == 2:
        return name in STATE
    if len(parts) == 3:
        return name in (*STATE, *FEATURE_STATE)
    return len(parts) == 4 and parts[2] == ".run" and name == "run-log.jsonl"


def split_settings(path, project):
    """Say whether a path is a split's engineering-loop.md: its budget and stop lines, not changed during a run."""
    parts = parts_of(path, project) if is_layout2(project) else None
    return bool(parts) and len(parts) == 2 and parts[1] == SPLIT_SETTINGS


def names_of_project(project):
    """Return ({feature name: [paths]}, [split names]) of a layout-2 project folder, casefolded."""
    paths = {"folder": project}
    try:
        features = loop_paths.feature_dirs(paths)
        splits = list(loop_paths.split_dirs(paths))
    except OSError:
        return {}, []
    found = {}
    for name, _, folder in features:
        found.setdefault(name.casefold(), []).append(folder)
    return found, [split.casefold() for split in splits]


def name_in_use(path, project):
    """Return the refusal for a write that makes a folder named like a feature or a split of the project that is in
    another place: one name, one folder, over every split. A folder that is there already is not made again."""
    parts = parts_of(path, project) if is_layout2(project) else None
    if not parts or parts[0].startswith("."):
        return []
    features, splits = names_of_project(project)
    real = os.path.relpath(path, project).split(os.sep)
    for depth in (0, 1):
        if len(parts) <= depth or os.path.lexists(os.path.join(project, *real[:depth + 1])):
            continue
        name, held = parts[depth], features.get(parts[depth], [])
        if name in splits or held:
            where = os.path.join(project, *real[:depth]).rstrip(os.sep)
            place = os.path.relpath(where, project) if depth else "the project"
            other = held[0] if held else "a split"
            return [f"specs repo: {name} is a new folder in {place}, but {name} is already the name of {other}: one "
                    "name, one folder, over every split. Use another name."]
    return []


def own_folder(path, project, run, how):
    """Return the refusal for a write by a feature session, in a layout-2 project, outside its own feature folder."""
    if not run or not is_layout2(project) or not inside(path, project) or inside(path, run):
        return []
    mine = os.path.basename(run.rstrip(os.sep))
    parts = parts_of(path, project)
    if parts and len(parts) >= 3 and os.path.isfile(os.path.join(project, *os.path.relpath(path, project).split(
            os.sep)[:2], loop_paths.FEATURE_FILE)):
        return [f"specs repo: feature {mine} may not change feature {parts[1]} ({how})."]
    relative = os.path.relpath(path, project).replace(os.sep, "/")
    return [f"specs repo: {relative} is outside this run's folder {os.path.relpath(run, project)}/: a feature "
            f"session changes only its own feature folder ({how})."]


def state_names(project):
    """Return the paths of the state files and every feature's own files in a layout-2 project folder."""
    found = []
    try:
        for _, folder in loop_paths.split_dirs({"folder": project}).items():
            found += [os.path.join(folder, name) for name in (*STATE, SPLIT_SETTINGS)]
        for _, _, folder in loop_paths.feature_dirs({"folder": project}):
            found += [os.path.join(folder, name) for name in (*FEATURE_STATE, *OTHER_FILES)]
            found.append(os.path.join(folder, ".run", "run-log.jsonl"))
    except OSError:
        pass
    return found


def split_names(project):
    """Return the names of the folders in a layout-2 project folder that a split may be: every folder not hidden, so a
    split the gate has not read (no split.md yet) still says the project has a run. Empty for another layout."""
    if not is_layout2(project):
        return []
    try:
        return sorted(name for name in os.listdir(project)
                      if not name.startswith(".") and os.path.isdir(os.path.join(project, name)))
    except OSError:
        return []


def project_files(project):
    """Return the approval.json and status.json of each split of a layout-2 project folder: they say a repo has a
    project, as project/approval.json and project/status.json do in layout 1."""
    return [os.path.join(project, split, name) for split in split_names(project)
            for name in ("approval.json", "status.json")]


def split_records(project, home):
    """Return the paths of each split's hash record and driver lock in the loop's home, filed as loop_paths.run_key
    names them (the key the driver uses); a folder that is no valid split name is keyed the same way by hand."""
    found = []
    for split in split_names(project):
        paths = {"folder": project, "project": os.path.basename(project)}
        try:
            key = loop_paths.run_key(paths, split)
        except loop_paths.NotSet:
            tag = hashlib.sha256(os.path.join(project, split).encode("utf-8")).hexdigest()[:10]
            key = f"{paths['project']}-{split}-{tag}"
        start = os.path.join(home, "project-run", key)
        found += [start + ".state.json", start + ".lock"]
    return found


ITEM_KEYS = {"feature", "base", "split_content", "feature_content"}


def parse_item(text, label, folder):
    """Return a layout-2 item.json as a dict; raise loop_paths.NotSet when it is not one for the feature folder.

    Exactly feature, base, split_content and feature_content, each a string: the feature is the folder's own name, the
    base is project/[split] of the split the folder sits in, and both contents are sha256 hashes.
    """
    try:
        item = json.loads(text)
    except ValueError as error:
        raise loop_paths.NotSet(f"cannot read {label}: {error}") from error
    shaped = isinstance(item, dict) and set(item) == ITEM_KEYS
    if not shaped or not all(isinstance(value, str) for value in item.values()):
        raise loop_paths.NotSet(f"{label} must hold exactly feature, base, split_content and feature_content, "
                                "each a string")
    folder = os.path.abspath(folder)
    if item["feature"] != os.path.basename(folder) \
            or item["base"] != "project/" + os.path.basename(os.path.dirname(folder)) \
            or not loop_paths.PROJECT_BRANCH.match(item["base"]) \
            or not all(loop_paths.APPROVAL.match(item[key]) for key in ("split_content", "feature_content")):
        raise loop_paths.NotSet(f"{label} must name its own feature folder ({os.path.basename(folder)}), the base "
                                f"project/{os.path.basename(os.path.dirname(folder))} of its split, and sha256 hashes")
    return item


def content_of(raw):
    """Return the approved content (loop_paths.approved_content) of an approval.json given as bytes, else None."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "approval.json")
        with open(path, "wb") as handle:
            handle.write(raw)
        try:
            return loop_paths.approved_content(path)
        except loop_paths.NotSet:
            return None


def lock_untouched(split, specs):
    """Say whether a split has never had a tests lock and has no feature merged: then the project lock rule has
    nothing to judge. A lock that was committed once, or a status.json that cannot be read, says no."""
    if os.path.lexists(os.path.join(split, "tests-lock.json")):
        return False
    try:
        done = loop_paths.run_in(specs, ["log", "-1", "--all", "--format=%H", "--",
                                         os.path.relpath(os.path.join(split, "tests-lock.json"), specs)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                                 timeout=60)
    except loop_paths.NotSet:  # a specs repo whose config or hooks are refused cannot be read: not untouched
        return False
    if done.returncode != 0 or done.stdout.strip():
        return False
    try:
        with open(os.path.join(split, "status.json"), encoding="utf-8") as handle:
            items = json.load(handle).get("items", {})
        return not any(isinstance(item, dict) and item.get("state") == "merged" for item in items.values())
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError):
        return False


def loop_names(paths):
    """Return (the project's folder name, its split names, its feature names) of a layout-2 project, for loop_file."""
    features, splits = names_of_project(paths["folder"])
    return (paths["project"],), tuple(sorted(splits)), tuple(sorted(features))


SPECS_READS = frozenset({"status", "log", "diff", "show", "ls-files", "ls-tree", "rev-parse", "rev-list", "blame",
                         "grep", "cat-file", "diff-tree", "diff-index", "diff-files", "describe", "shortlog",
                         "whatchanged", "show-ref", "for-each-ref", "merge-base", "name-rev", "check-ignore",
                         "count-objects", "version", "help", "ls-remote"})
SPECS_WRITES = frozenset({"add", "commit", "rm", "mv", "fetch", "push"})  # their paths and remotes are judged elsewhere
BRANCH_LISTING = frozenset({"-a", "-r", "-v", "-vv", "-l", "--list", "--show-current", "--all", "--remotes",
                            "--verbose"})


def is_specs_repo(folder, specs):
    """Say whether a folder is in a specs repo (the resolved paths of the specs repos the loop knows)."""
    top = loop_paths.production_root(folder)
    return top is not None and any(same(top, place) for place in specs)


def checkout_feature(root):
    """Return the feature a work checkout is (the loop home's work/<project>/<feature>), else None."""
    work = work_folder()
    if not root or not inside(root, work):
        return None
    below = os.path.relpath(os.path.realpath(root), work).split(os.sep)
    return below[1] if len(below) == 2 and below[0] != "." else None


RECURSIVE_PROGRAMS = frozenset({"tar", "bsdtar", "pax", "cpio", "rsync", "zip", "unzip", "7z", "7za", "tree", "scp"})
RECURSIVE_FLAGGED = frozenset({"cp", "mv", "grep", "egrep", "fgrep", "rgrep", "rg", "ag", "ack", "ls", "diff", "du",
                               "install", "chmod", "chown", "chgrp", "zgrep", "bzgrep"})  # with -r, -R or --recursive
SEARCHERS = frozenset({"find"})  # recursive, but only reads names unless it runs or writes something
FIND_ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
RECURSIVE_FLAG = re.compile(r"^-[A-Za-z]*[rR][A-Za-z]*$|^--recursive$|^--directories=recurse$")
ARCHIVE_FLAG = re.compile(r"^-[A-Za-z]*a[A-Za-z]*$|^--archive$")  # cp -a, rsync -a, scp: recursive
HOME_ASSIGN = re.compile(r"(?<![\w-])ENGINEERING_LOOP_HOME=(\"[^\"]*\"|'[^']*'|\S*)")
HOME_UNSET = re.compile(r"(?:\bunset\b|\s-u|\s--unset(?:=|\s+)|\benv\s+-\w*i)\s*ENGINEERING_LOOP_HOME\b")
HOME_REFUSAL = ("loop settings: ENGINEERING_LOOP_HOME is the loop's own folder, with the grants a person gives; a "
                "command does not set it to another folder or unset it ({how}).")
HOME_WORD_REFUSAL = ("loop settings: {word} is the loop's home or a folder above it, and this command {does} "
                     "everything below it, the folder of the person's grants among it ({how}).")


def recursion(tokens):
    """Return what a simple command does to every file below the folders it names (a phrase), or '': a program that
    reads or writes a tree (tar, zip, rsync, find that acts), or an option that makes another one recurse."""
    if not tokens:
        return ""
    program = re.split(r"[/\\]", tokens[0])[-1].lower()
    program = re.sub(r"\.exe$", "", program)
    options = [token for token in tokens[1:] if token.startswith("-")]
    if program in RECURSIVE_PROGRAMS:
        return f"{program} reads or writes"
    if program in SEARCHERS:
        return "find acts on" if any(token in FIND_ACTS for token in tokens[1:]) else ""
    if program not in RECURSIVE_FLAGGED:  # -R means a repo to gh and -r a reverse to sort: only these programs recurse
        return ""
    flag = next((token for token in options if RECURSIVE_FLAG.match(token)
                 and (program != "ls" or "R" in token or token == "--recursive")), None)
    if flag is None and program in ("cp", "scp", "rsync"):
        flag = next((token for token in options if ARCHIVE_FLAG.match(token)), None)
    return f"{program} {flag} reads or writes" if flag else ""


def recursion_words(tokens, folder, how="a command"):
    """Return the refusal for a recursive command whose folder, or a word of which, is the loop's home or a folder above
    it: everything below, the per-line grants too, is read or written (a copy, an archive, a search, a listing)."""
    does = recursion(tokens)
    if not does:
        return []
    home = os.path.realpath(loop_paths.home())

    def wanted(path):
        """Say whether a resolved path is the loop's home or a folder above it."""
        return same(path, home) or os.path.normcase(home).startswith(os.path.normcase(path).rstrip(os.sep) + os.sep)
    hit = words_reaching(tokens[1:], "", folder, wanted)
    if not hit and wanted(os.path.realpath(folder)):
        hit = ["the command's folder"]
    return [HOME_WORD_REFUSAL.format(word=word, does=does, how=how) for word in hit[:1]]


SPECS_COMMAND_REFUSAL = ("specs repo: git {word} {does} in a specs repo; the remote, the config, the hooks and the "
                         "repositories under it decide what the driver's git runs on this machine, so no session "
                         "writes them (any session kind; reading with status, log, show, diff or grep stays allowed).")
CONFIG_READS = ("--get", "--get-all", "--get-regexp", "--list", "-l")
INIT_WORDS = ("init", "clone")


def in_specs(path, specs):
    """Say whether a path is in a specs repo or is one, by where it resolves (never by asking git, which finds a nested
    repository first)."""
    real = os.path.realpath(path)
    return any(inside(real, place) for place in specs)


def specs_command_refusal(word, args, target, specs):
    """Return the refusal for a git command that changes what git runs in a specs repo, for any session (a person's own
    session included, a feature session too): config, remote, gc, maintenance, hook, submodule, worktree (other than
    list) and a repository created inside a specs repo (init, clone). The reads of config and remote stay allowed."""
    if word in INIT_WORDS:
        plain = [token for token in args if not token.startswith("-")]
        place = plain[-1] if plain and (word == "init" or len(plain) > 1) else "."
        if in_specs(os.path.join(target, place), specs) or (word == "clone" and in_specs(target, specs)):
            return [SPECS_COMMAND_REFUSAL.format(word=word, does="would create a repository (a .git folder)")]
        return []
    if not in_specs(target, specs):
        return []
    plain = [token for token in args if not token.startswith("-")]
    if word == "config" and args[:1] and args[0] in CONFIG_READS:
        return []
    if word == "remote" and (args in ([], ["-v"], ["--verbose"]) or args[:1] in (["show"], ["get-url"])):
        return []
    if word == "worktree" and plain[:1] == ["list"]:
        return []
    if word == "grep" and any(token == "--open-files-in-pager" or token.startswith(("-O", "--open-files-in-pager="))
                              or re.match(r"^-[A-Za-z]*O", token) for token in args if token != "--"):
        return [SPECS_COMMAND_REFUSAL.format(word=word, does="-O runs a program on the matches")]
    if word in ("config", "remote", "gc", "maintenance", "hook", "submodule", "worktree"):
        return [SPECS_COMMAND_REFUSAL.format(word=word, does="changes the config, the remote or the hooks, or runs a "
                                                                "program,")]
    return []


GIT_FOLDER = re.compile(r"^(?:\.git|git~\d+)$", re.IGNORECASE)
GIT_REFUSAL = ("specs repo: {place} is in the .git folder of the specs repo: its hooks, config, index and refs decide "
               "what every git command there runs and records, and a session never writes them by hand ({how}).")


NESTED_REFUSAL = ("specs repo: {place} would be a git repository inside a specs repo; git there would run what its "
                  "config names (a filter, a hook, an fsmonitor) as the person, so no session creates or writes a "
                  ".git in a specs repo ({how}).")


def specs_git_refusal(path, specs, how):
    """Return the refusal for a write to the .git folder of a specs repo (a hook, the config, HEAD, the index, a ref,
    or the folder itself), as a list."""
    parts = os.path.realpath(path).split(os.sep)
    for index, part in enumerate(parts):
        if GIT_FOLDER.match(part.rstrip(" .")):
            top = os.sep.join(parts[:index]) or os.sep
            if any(same(top, place) for place in specs):
                return [GIT_REFUSAL.format(place=os.sep.join(parts[index:]) or ".git", how=how)]
            if any(inside(top, place) for place in specs):
                return [NESTED_REFUSAL.format(place=os.sep.join(parts[index:]) or ".git", how=how)]
    return []


ACCOUNT_REFUSAL = ("account git config: {word} is the person's own git config (~/.gitconfig, ~/.config/git, "
                   "$XDG_CONFIG_HOME/git) and {program} is not one of the few commands that only read ({how}): what is "
                   "written there (a filter, an alias, a hook path, a credential helper) is run by git as the person "
                   "in every repository, so a session never writes it.")
ACCOUNT_GIT_REFUSAL = ("account git config: `git config {scope}` writes the person's own git config, which decides "
                       "what git runs in every repository ({how}); a session never changes it. A person runs it.")


def account_places():
    """Return the resolved files and folders that are the account's own git config: ~/.gitconfig, ~/.config/git,
    $XDG_CONFIG_HOME/git and $GIT_CONFIG_GLOBAL, for the home the environment names and the home of the account in
    the password database (a session may set HOME, never the second)."""
    homes_ = {os.path.expanduser("~"), os.environ.get("HOME") or ""}
    try:
        import pwd
        homes_.add(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        pass
    places = {os.environ.get("GIT_CONFIG_GLOBAL") or ""}
    for home in homes_ - {""}:
        places |= {os.path.join(home, ".gitconfig"), os.path.join(home, ".config", "git")}
    if os.environ.get("XDG_CONFIG_HOME"):
        places.add(os.path.join(os.environ["XDG_CONFIG_HOME"], "git"))
    named = places - {""}
    return sorted({os.path.realpath(place) for place in named} | {os.path.abspath(place) for place in named})


def in_account_config(path):
    """Say whether a resolved path is the account's git config, or a file in its git folder."""
    return any(inside(path, place) for place in account_places())


def account_refusal(path, how):
    """Return the refusal for a file-tool or find-action write to the account's git config, as a list."""
    return [ACCOUNT_REFUSAL.format(word=path, program="the " + how, how=how)] if in_account_config(path) else []


def account_named(tokens, text, folder, how="a command"):
    """Return the refusal for a simple command that is not a plain reader and names the account's git config, or
    runs in its folder: a write (a redirect, tee, cp, mv, sed -i, an editor, an archive) by any word."""
    if not tokens or reads_only(tokens):
        return []
    program = program_of(tokens)
    if program in LAUNCHERS or program.startswith("<") or program == "git":
        return []
    places = account_places()
    hit = words_reaching(tokens[1:], text, folder, in_account_config, contains=places)
    if not hit and in_account_config(os.path.realpath(folder)):
        hit = ["the command's folder"]
    return [ACCOUNT_REFUSAL.format(word=word, program=program, how=how) for word in hit[:1]]


IDENTITY_KEYS = ("user.name", "user.email")
GLOBAL_NAMES = ("HOME", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL")


def written_global(assigned):
    """Return the real paths `git config --global` writes for a command given the NAME=value words before it (those of
    HOME, XDG_CONFIG_HOME and GIT_CONFIG_GLOBAL count, the process's own environment for the rest), or None when a
    value is built at run time. git writes GIT_CONFIG_GLOBAL when set; else ~/.gitconfig, unless that is absent and
    $XDG_CONFIG_HOME/git/config (or ~/.config/git/config) exists."""
    values = {name: os.environ.get(name) for name in GLOBAL_NAMES}
    for name in GLOBAL_NAMES:
        if name in (assigned or {}):
            values[name] = assigned[name]
    if any(value and re.search(r"[$`]", value) for value in values.values()):
        return None
    if values["GIT_CONFIG_GLOBAL"] is not None and values["GIT_CONFIG_GLOBAL"] != "":
        return [os.path.realpath(os.path.expanduser(values["GIT_CONFIG_GLOBAL"]))]
    home = os.path.expanduser(values["HOME"]) if values["HOME"] else os.path.expanduser("~")
    user = os.path.join(home, ".gitconfig")
    xdg = os.path.join(os.path.expanduser(values["XDG_CONFIG_HOME"]) if values["XDG_CONFIG_HOME"]
                       else os.path.join(home, ".config"), "git", "config")
    return [os.path.realpath(xdg if not os.path.exists(user) and os.path.exists(xdg) else user)]


def account_git_config(tokens, folder, how="a command", assigned=None):
    """Return the refusal for `git config` that writes the account's own config: --global, or a --file that names one
    of its files (also `git -C x config`).

    Allowed: `git config --global user.name <value>` and `user.email` (the person's own identity, which nothing runs),
    and a --global that writes a file that is not the account's (`HOME=/x git config --global ...`, or
    `GIT_CONFIG_GLOBAL=/x git config --global ...`: `assigned` holds the NAME=value words before the command)."""
    if not tokens or program_of(tokens) != "git" or "config" not in tokens:
        return []
    assigned = dict(assigned or {})
    for index, token in enumerate(tokens[:tokens.index("config")]):
        if token == "-c" and index + 1 < len(tokens) and tokens[index + 1].startswith("engineeringloop.envvalue="):
            name, _, value = tokens[index + 1][len("engineeringloop.envvalue="):].partition("=")
            assigned[name] = value
    parsed = gate_config.parse(tokens[tokens.index("config") + 1:])
    if not gate_config.writes(parsed) and parsed.action != "edit":
        return []
    named = [os.path.realpath(os.path.join(folder, gate_trust.home_path(name))) for name in parsed.files[-1:]]
    if "global" in parsed.scopes and not named:
        where = written_global(assigned)
        if where is not None and not any(in_account_config(path) for path in where):
            return []
        flags = [token for token in tokens[tokens.index("config") + 1:] if token.startswith("-")]
        if parsed.action in (None, "set") and len(parsed.names) == 2 and parsed.names[0].lower() in IDENTITY_KEYS \
                and flags == ["--global"] and not parsed.unreadable:
            return []
    if "global" in parsed.scopes and not named or any(in_account_config(path) for path in named):
        return [ACCOUNT_GIT_REFUSAL.format(scope="--global" if "global" in parsed.scopes else "--file", how=how)]
    return []


def spelled_long(flag, names):
    """Say whether a long option is one of names, or an abbreviation of one (git takes `--forc` for `--force`)."""
    name = flag.split("=")[0]
    return name.startswith("--") and len(name) > 2 and any(full.startswith(name) for full in names)


def short_cluster(flag, letters, takes=""):
    """Say whether a short option, or a cluster of them (-nOsh), holds one of the letters before one that takes a value
    (the rest of the cluster is then that value)."""
    if not re.match(r"-[A-Za-z0-9]", flag):
        return False
    for letter in flag[1:]:
        if letter in letters:
            return True
        if letter in takes:
            return False
    return False


def network_or_pager(word, args):
    """Return the refusal for a fetch, push or grep of a feature session that moves a local ref, deletes or forces a
    remote one, or runs a pager program: allowed only in the plain forms (options read as git reads them: clusters of
    short ones, an abbreviated long one)."""
    flags = [token for token in args if token.startswith("-")]
    plain = [token for token in args if not token.startswith("-")]
    if word == "grep":
        bad = [flag for flag in flags
               if short_cluster(flag, "O", "ABCefm") or spelled_long(flag, ("--open-files-in-pager",))]
        return [f"specs repo: git grep {bad[0]} runs a program on the files it finds."] if bad else []
    if word == "fetch":
        refused = ("--update-head-ok", "--refmap", "--force", "--prune", "--prune-tags", "--tags", "--set-upstream",
                   "--negotiation-tip", "--upload-pack")
        bad = [flag for flag in flags if spelled_long(flag, refused) or short_cluster(flag, "fptu", "jo")]
        written = [spec for spec in plain[1:] if ":" in spec]
        if bad or written:
            return ["specs repo: git fetch of a refspec that writes a local branch, or with force, prune, tags or "
                    "update-head-ok, moves a ref the sessions share; fetch the remote, or a branch, plainly."]
        return []
    refused = ("--force", "--force-with-lease", "--force-if-includes", "--delete", "--mirror", "--prune", "--all",
               "--tags", "--receive-pack", "--exec", "--set-upstream", "--repo", "--signed", "--push-option")
    bad = [flag for flag in flags if spelled_long(flag, refused) or short_cluster(flag, "fdu", "o")]
    forced = [spec for spec in plain[1:] if spec.startswith(("+", ":")) or ":+" in spec]
    if bad or forced:
        return ["specs repo: git push with force, delete, mirror, all, tags, or a refspec that forces or deletes, "
                "rewrites or removes a branch the sessions share; push a branch plainly."]
    return []


SPECS_GIT_READERS = frozenset({
    "cat", "head", "tail", "ls", "stat", "wc", "file", "grep", "egrep", "fgrep", "rg", "diff", "cmp", "sha1sum",
    "sha256sum", "md5sum", "shasum", "du", "readlink", "realpath", "dirname", "basename", "test", "[", "[[", "echo",
    "printf", "pwd", "cd", "pushd", "popd", "which", "type", "true", "false", "od", "strings"})
SPECS_GIT_NAMED = (
    "specs repo: {word} is the .git folder of the specs repo or a path in it, and {program} is not one of the few "
    "commands that only read ({how}): what is unpacked, copied, patched, fetched or written there can plant a hook or "
    "change the config every git command runs.")
EXEC_ACTS = ("-exec", "-execdir", "-ok", "-okdir")
WRITING_ACTS = ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls")


def reads_only(tokens):
    """Say whether a simple command is one that only reads (an allow-list of programs; rg without --pre; a find whose
    every action is such a program or none)."""
    program = program_of(tokens)
    if program == "find":
        if any(token in WRITING_ACTS for token in tokens[1:]):
            return False
        for index, token in enumerate(tokens):
            if token in EXEC_ACTS:
                run = [word for word in tokens[index + 1:index + 2] if word not in (";", "+")]
                if not run or not reads_only(run) or program_of(run) == "git":
                    return False
        return True
    return program in SPECS_GIT_READERS and not (program == "rg" and any(t.startswith("--pre") for t in tokens))


def specs_git_named(tokens, text, folder, specs, how="a command"):
    """Return the refusal for a simple command that is not a plain reader (or git, judged by its own words) and names,
    or runs in, the .git folder of a specs repo (git too: `cd <specs>/.git && git config ...` is a command on the .git
    folder, as `git -C <specs>/.git` is): an archive, a patch, a download, an editor, a split, an awk or sed that
    writes, a find that acts, all write there by words no list of writers could name. (An archive unpacked into the
    specs repo with a .git member is not seen; the driver runs its git there with hooks off.)"""
    if not tokens or not specs or reads_only(tokens):
        return []
    program = program_of(tokens)
    if program in LAUNCHERS or program.startswith("<"):
        return []
    gits = [os.path.join(place, ".git") for place in specs]

    def in_git(path):
        """Say whether a resolved path is a specs repo's .git folder or in it."""
        return any(inside(path, git) for git in gits)

    hit = words_reaching(tokens[1:], text, folder, in_git, contains=gits)
    if not hit and in_git(os.path.realpath(folder)):
        hit = ["the command's folder"]
    return [SPECS_GIT_NAMED.format(word=word, program=program, how=how) for word in hit[:1]]


VERIFY_MARKER = ".git/engineering-loop-verify-checkout"  # what verify_checkout.py prepare writes in a checkout
VERIFY_INTO = ("verify checkout: {word} is, or holds, a git repository, and {program} would put it in {place}, where "
               "the driver keeps the verify checkouts it made; the driver's git runs there as the person, with the "
               "config that repository carries, so no session copies, moves or unpacks one in ({how}). "
               "`verify_checkout.py prepare` makes a checkout.")
VERIFY_EXTRACT = ("verify checkout: {program} unpacks into {place}, where the driver keeps the verify checkouts it "
                  "made, and what it unpacks may hold a git repository whose config the driver's git would run as "
                  "the person; no session unpacks there ({how}).")
VERIFY_REMOVE = ("verify checkout: {word} is a verify checkout the driver made (or a folder that holds them) and "
                 "{program} would remove or move it, so a copy could take its place; `verify_checkout.py clean` "
                 "removes one ({how}).")
COPIERS = frozenset({"cp", "mv", "rsync", "install", "scp"})
UNPACKERS = frozenset({"tar", "bsdtar", "gtar", "unzip", "pax", "cpio", "7z", "7za", "7zr"})
UNPACK_FLAG = re.compile(r"^-[A-Za-z]*x[A-Za-z]*$|^--(?:extract|get)$")
TARGET_FLAGS = ("-C", "--directory", "-d", "-D", "-o")  # where an unpacker writes: tar -C, unzip -d, cpio -D, 7z -o
REMOVERS = frozenset({"rm", "unlink", "rmdir", "mv", "shred"})
TREE_LIMIT = 5000  # folders looked through for a .git in a source; a bigger tree counts as holding one


def verify_places(specs):
    """Return the resolved `.run/verify` folders of the specs repos, where the driver makes its checkouts by default."""
    return [os.path.realpath(os.path.join(top, ".run", "verify")) for top in specs]


def recorded_checkouts(specs):
    """Return the resolved verify checkouts the loop home's record lists, and any folder under a specs repo's
    `.run/verify` that carries the marker `verify_checkout.py prepare` writes."""
    found = set(loop_paths.driver_checkouts())
    for place in verify_places(specs):
        try:
            names = os.listdir(place)
        except OSError:
            continue
        found |= {os.path.realpath(os.path.join(place, name)) for name in names
                  if os.path.isfile(os.path.join(place, name, *VERIFY_MARKER.split("/")))}
    return found


def holds_repo(path):
    """Say whether a resolved path is a .git folder, or a folder with a .git entry at or below it (a tree too big to
    look through counts as holding one)."""
    if GIT_FOLDER.match(os.path.basename(path.rstrip(os.sep)).rstrip(" .")):
        return True
    seen = 0
    for _, names, files in os.walk(path):
        if any(GIT_FOLDER.match(name.rstrip(" .")) for name in [*names, *files]):
            return True
        seen += 1
        if seen > TREE_LIMIT:
            return True
    return False


def unpacks(program, args):
    """Say whether a simple command of an unpacking program unpacks (rather than lists, tests or makes an archive)."""
    if program in ("unzip",):
        return not any(re.match(r"^-[A-Za-z]*[lptvz]", word) for word in args if word.startswith("-"))
    if program in ("7z", "7za", "7zr"):
        return args[:1] in (["x"], ["e"])
    if program == "cpio":
        return any(re.match(r"^-[A-Za-z]*i|^--extract$", word) for word in args)
    if program == "pax":
        return any(re.match(r"^-[A-Za-z]*r", word) for word in args)
    return any(UNPACK_FLAG.match(word) for word in args) or bool(args and re.match(r"^[A-Za-z]*x[A-Za-z]*$", args[0]))


def unpack_target(args):
    """Return the folder an unpacker is told to write in (-C, --directory, -d, -D, -o), or None for the current one."""
    for index, word in enumerate(args):
        if word in TARGET_FLAGS[:4] and index + 1 < len(args):
            return args[index + 1]
        if word.startswith("--directory="):
            return word.split("=", 1)[1]
        if word.startswith(("-C", "-d", "-D", "-o")) and not word.startswith("--") and len(word) > 2:
            return word[2:]
    return None


def verify_refusal(tokens, folder, specs, how="a command"):
    """Return the refusal for a command that puts a git repository into `<specs>/.run/verify` (a copy, a move, a sync,
    an unpacking: the folder where the driver's verify checkouts are, whose git runs as the person) or that removes or
    moves a verify checkout the driver made (so that a copy could take its place). For every kind of session. Whatever a
    session writes inside a checkout, `.gitattributes` too, stays allowed: the config check before the driver's git
    there (loop_paths.guard) makes it harmless."""
    if not tokens or not specs or tokens[0].startswith("<"):
        return []
    program = program_of(tokens)
    args = [word for arg in tokens[1:] for word in gate_folders.braces(arg)]
    places = verify_places(specs)

    def under(path):
        """Say whether a resolved path is a verify folder or in one."""
        return any(inside(path, place) for place in places)

    def reaches(word):
        """Say whether a word names a place in a verify folder; a word built at run time counts when it spells it."""
        if BUILT.search(word):
            return bool(re.search(r"verify|\.run", word))
        return any(under(path) for path in names_of(word, folder))

    plain = [word for word in args if not word.startswith("-")]
    if program in UNPACKERS and unpacks(program, args):
        target = unpack_target(args)
        if (reaches(target) if target else under(os.path.realpath(folder))):
            return [VERIFY_EXTRACT.format(program=program, place=target or folder, how=how)]
    if program in COPIERS and plain:
        given = next((word for index, flag in enumerate(args) if index + 1 < len(args) and flag in ("-t",
                      "--target-directory") for word in [args[index + 1]]), None)
        given = given or next((word.split("=", 1)[1] for word in args if word.startswith("--target-directory=")), None)
        target = given or plain[-1]
        sources = plain if given else plain[:-1]
        if reaches(target):
            for word in sources:
                if BUILT.search(word) or any(holds_repo(path) for path in names_of(word, folder)):
                    return [VERIFY_INTO.format(word=word, program=program, place=target, how=how)]
    kept = recorded_checkouts(specs)
    inside_verify = {check for check in kept if under(check)}

    def removed(path):
        """Say whether a resolved path is a recorded checkout, or a folder above one in a verify folder."""
        return any(same(path, check) for check in kept) or any(same(path, place) or same(path, os.path.dirname(place))
                                                               for place in places) \
            or any(inside(check, path) for check in inside_verify)
    words = plain
    if program in REMOVERS:
        words = plain[:-1] if program == "mv" and len(plain) > 1 and not any(
            flag in ("-t", "--target-directory") or flag.startswith("--target-directory=") for flag in args) else plain
    elif program == "find" and any(word in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for word in args):
        words = find_roots(tokens)
    else:
        return []
    for word in words:
        if BUILT.search(word):
            if re.search(r"verify|\.run|engineering-loop-verify", word):
                return [VERIFY_REMOVE.format(word=word, program=program, how=how)]
            continue
        if any(removed(path) for path in names_of(word, folder)):
            return [VERIFY_REMOVE.format(word=word, program=program, how=how)]
    return []


CARRIED_REFUSAL = ("specs repo: {program} runs on words {how} hands it that the gate cannot read, and a word of the "
                   "command line names {place} (or it runs in {where}); a program that writes is not given paths that "
                   "way next to the specs repo's .git, the grants or the loop's home.")


def carried_findings(run, folder, whole, specs, how="a command"):
    """Return the refusal for a program that xargs, parallel or a `while read` loop runs on words from its input: they
    are not known, so it is refused when any word of the whole command line names a protected path (a specs repo, its
    .git, the loop's home, the grant folder), or when its folder is in a specs repo or in the loop's home (but not in
    a feature checkout). A program that only reads is not refused."""
    if not run or reads_only(run) or program_of(run) in LAUNCHERS:
        return []
    gits = [os.path.join(place, ".git") for place in specs]
    places = homes()

    def wanted(path):
        """Say whether a resolved path is in a .git folder, a specs repo itself, a loop home, or in the grant folder."""
        return any(inside(path, git) for git in gits) or any(same(path, top) for top in specs) \
            or any(same(path, home) for home in places) or in_grants(path)
    program = program_of(run)
    hit = words_reaching([], whole, folder, wanted, contains=[*gits, grant_folder()])
    if hit:
        return [CARRIED_REFUSAL.format(program=program, how=how, place=hit[0], where="a protected folder")]
    place = os.path.realpath(folder)
    in_home = any(inside(place, home) for home in places) and not inside(place, work_folder())
    if in_home or any(inside(place, top) for top in specs):
        return [CARRIED_REFUSAL.format(program=program, how=how, place="a protected path", where=place)]
    return []


def find_reaches_git(tokens, folder, specs):
    """Return the root of a find that acts (not only reads) when it is, holds or sits in a specs repo's .git folder."""
    if program_of(tokens) != "find" or reads_only(tokens):
        return ""
    for root in find_roots(tokens) or ["."]:
        place = os.path.realpath(os.path.join(folder, os.path.expanduser(root)))
        if any(inside(place, os.path.join(top, ".git")) or inside(os.path.join(top, ".git"), place) for top in specs):
            return root
    return ""


def find_roots(tokens):
    """Return the folders a find command searches: its words before the first option, test or parenthesis."""
    roots = []
    for token in tokens[1:]:
        if token.startswith("-") or token in ("(", "!", ")", ","):
            break
        roots.append(token)
    return roots


SAFE_HOME_PROGRAMS = frozenset({"cd", "pushd", "popd", "ls", "pwd", "echo", "printf", "stat", "test", "[", "[[",
                                "dirname", "basename", "realpath", "readlink", "which", "type", "command", "df", "du",
                                "true", "false", "mkdir", "touch", "git", "gh"})
LAUNCHERS = frozenset({"chroot", "unshare", "nsenter", "env", "strace", "ltrace", "setpriv", "runuser", "nohup", "nice",
                       "time", "timeout", "stdbuf", "ionice", "prlimit", "setsid", "sudo", "exec", "xargs", "parallel"})
HOME_NAMED_REFUSAL = ("loop settings: {word} is the loop's home or a folder above it, which holds the person's grants; "
                      "{program} is not one of the few commands that only look at a folder's name ({how}).")


def homes():
    """Return the resolved folders the loop's home may be: where the steps read grants, and the settings' own."""
    return {os.path.realpath(person_step.home()), os.path.realpath(loop_paths.home())}


def home_named(tokens, folder, how="a command"):
    """Return the refusal for a command, other than the few that only look at names, with a word that is the loop's home
    or a folder above it, or that runs in one: whatever it reads, copies, packs or runs there reaches the grants (a
    search, a pipe from find, a substitution, an archive with the path fused to its flag, `cd <home> && rg x`)."""
    if not tokens:
        return []
    program = program_of(tokens)
    if program in SAFE_HOME_PROGRAMS or program in LAUNCHERS or program.startswith("<"):
        return []  # git and gh read no tree by a path; a launcher runs a command whose own words are judged
    places = homes()

    def wanted(path):
        """Say whether a resolved path is a loop home or a folder above one."""
        return any(same(path, home) or os.path.normcase(home).startswith(os.path.normcase(path).rstrip(os.sep) + os.sep)
                   for home in places)
    hit = words_reaching(tokens[1:], "", folder, wanted, skip=lambda path: inside(path, work_folder()))
    place = os.path.realpath(folder)
    if not hit and any(inside(place, home) for home in places) and not inside(place, work_folder()) \
            and not any(inside(place, specs) for specs in gate_folders.known_specs()):
        hit = ["the command's folder"]  # `cd <home> && rg x` reads the grants with no word naming the home
    return [HOME_NAMED_REFUSAL.format(word=word, program=program, how=how) for word in hit[:1]]


STEP_SCRIPT = re.compile(r"check_backlog|project_run|project_step|loop_features")
HOME_VARIABLE = re.compile(r"(?<![\w-])(?:HOME|USERPROFILE)=")
COMPUTED_NAME = re.compile(r"\b(?:export|declare|typeset|readonly|env)\b[^;&|\n]*?\s(?:-\w+\s+)*"
                           r"[\"']?\S*(?:\$\{?\w+\}?|`[^`]*`|\$\([^)]*\))\S*=")
LOOP_NAME = re.compile(r"ENGINEERING_LOOP(?!_SPECS|_ITEM|_ALLOWED|_FEATURE)")
NAME_VERBS = re.compile(r"\b(?:eval|declare|typeset|printf\s+-v|read|export|unset|env|set|source)\b|(?:^|\s)\.\s")
EXPANSION_OF_HOME = re.compile(r"\$\{?ENGINEERING_LOOP_HOME\}?")


def home_override(command, how="a command"):
    """Return the refusal for a command that sets ENGINEERING_LOOP_HOME to another folder than the session's own, or
    unsets it, or builds its name (export $E=, ENGINEERING_LOOP_${X}HOME=, eval, declare, printf -v, env), or sets HOME
    or USERPROFILE in a command that mentions a person's step script."""
    own = os.path.realpath(person_step.home())
    found = []
    for value in HOME_ASSIGN.findall(command):
        value = value.strip("\"'")
        if BUILT.search(value) or not value or os.path.realpath(os.path.expanduser(value)) != own:
            found.append(value)
    bare = EXPANSION_OF_HOME.sub("", command)
    if found or HOME_UNSET.search(command) or COMPUTED_NAME.search(command) \
            or LOOP_NAME.search(bare) and NAME_VERBS.search(bare) and not (HOME_ASSIGN.search(command) and not found) \
            or HOME_VARIABLE.search(command) and STEP_SCRIPT.search(command):
        return [HOME_REFUSAL.format(how=how)]
    return []
