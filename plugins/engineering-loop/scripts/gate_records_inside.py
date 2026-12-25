"""The gate's rules for records that lie inside the project: what may reach `.engineering-loop/` from it.

Outside, no command on the project's own files comes near the records. Inside, a tree-wide one may: it is judged by
whether it can reach them, so honest work on the project's files passes."""
import fnmatch
import os
import re

import gate_folders
import gate_gitargs
import loop_paths
from gate_base import git, names
from gate_layout2_specs import reads_only
from gate_layout2_verify import find_roots
from records_place import FOLDER, inside, main_root, outside_projects, same

MOST = 20000  # names of the records a find is compared with; more count as reached
ADDED = ("specs repo: git {word} here would put {folder}/, the loop's own notes, into the project's commits. Name the "
         "project's own files instead.")
STAGED = ("specs repo: {folder}/ holds the loop's own notes and never goes into a commit of the project. Take it "
          "out of the index: git rm --cached -r -f {folder} (the folder itself stays).")
PUSHED = ("specs repo: the commit to push holds {folder}/, the loop's own notes. Nothing was pushed: a person "
          "decides how it is taken out of the branch.")
CLEANED = ("specs repo: git clean with two forces would delete {folder}/, the loop's notes and their history. One -f "
           "leaves it: git clean -fdx.")
FOUND = ("specs repo: this find can reach {folder}/, the loop's own notes, and changes what it finds. Give it a -name "
         "that no file there has (-name '*.py'), or leave the folder out before the action: "
         "-not -path './{folder}/*' -type f.")
DOTS = ("specs repo: with dotglob or GLOBIGNORE a * also takes {folder}/, the loop's own notes. Run it without, or "
        "name the files.")
TOPS = re.compile(r"(?:^|[\s;|&(])(?:rm|mv|shred|chmod|chown|sed|truncate|unlink)\b[^;|&\n]*\s(?:\./)?\*(?=[\s;|&)]|$)")
PLAIN_NAME = re.compile(r"[\w.*?+@ -]+\Z")  # a pattern read here exactly as find reads it
ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
JOINS = ("-o", "-or", ",", "(", ")", "\\(", "\\)")


def places(specs=None):
    """Return the records folders that lie inside a project, of these specs repos (default: every one known)."""
    found = []
    for path in gate_folders.known_specs() if specs is None else specs:
        try:
            outside_projects(path)
        except loop_paths.NotSet:
            found.append(path)
    return found


def said(text, **slots):
    """Return a refusal with the folder's name and its other marks filled in."""
    return text.format(folder=FOLDER, **slots)


def below(place, folder):
    """Say whether a records folder lies strictly below a folder."""
    return inside(os.path.dirname(place), os.path.realpath(folder))


def reaches(spec, folder, place):
    """Say whether a git pathspec, given in a folder, takes the records folder, something in it or a folder above."""
    if spec.startswith(":") or re.search(r"[*?\[]", spec):
        listed = names(git(folder, "ls-files", "--others", "--directory", "--full-name", "-z", "--", spec,
                           check=False))
        return any(name.split("/")[0] == FOLDER for name in listed) or FOLDER in spec
    real = os.path.realpath(os.path.join(folder, spec))
    return same(real, place) or inside(real, place) or below(place, real)


def git_refusals(word, args, target):
    """Return the refusal of a git command that would stage or delete the records inside its project, as a list."""
    if word not in ("add", "stage", "update-index", "clean"):
        return []
    root = loop_paths.production_root(target)
    place = next((one for one in places() if root and same(os.path.dirname(one), root)), None)
    if place is None:
        return []
    if word == "update-index":
        hit = any(FOLDER in re.split(r"[/\\,]", token) for token in args)
        return [ADDED.format(word=word, folder=FOLDER)] if hit else []
    if word == "clean":
        return [CLEANED.format(folder=FOLDER)] if cleans(args, target, place) else []
    if not gate_gitargs.given("add", args, "force"):
        return []
    read = gate_gitargs.read("add", args)
    specs = read.operands + read.paths
    hit = any(reaches(spec, target, place) for spec in specs) if specs else \
        gate_gitargs.given("add", args, "all", "pathspec-from-file", "update")
    return [ADDED.format(word=word + " -f", folder=FOLDER)] if hit else []


def cleans(args, target, place):
    """Say whether a git clean deletes the records folder: git leaves a repository of its own to a second force."""
    letters, long, specs, spare, index = "", [], [], [], 0
    while index < len(args):
        token, index = args[index], index + 1
        if token == "--":
            specs += args[index:]
            break
        if token.startswith("--"):
            long.append(token)
            flag, equals, value = token.partition("=")
            if flag == "--exclude":
                spare.append(value if equals else "".join(args[index:index + 1]))
                index += 0 if equals else 1
        elif token.startswith("-") and len(token) > 1:
            held = token[1:].partition("e")
            letters += held[0]
            if held[1]:
                spare.append(held[2] or "".join(args[index:index + 1]))
                index += 0 if held[2] else 1
        else:
            specs.append(token)
    forces = letters.count("f") + sum("--force".startswith(one) and len(one) > 3 for one in long)
    dry = "n" in letters or any("--dry-run".startswith(one) and len(one) > 3 for one in long)
    if forces < 2 or dry or not specs and "d" not in letters:
        return False
    if not set(letters) & set("xX") and git(target, "check-ignore", "-q", place, check=False) is not None:
        return False  # git is told to leave it out, and only -x and -X look at such files
    if "X" not in letters and FOLDER in (one.strip("/") for one in spare):
        return False
    return any(reaches(spec, target, place) for spec in specs) if specs else below(place, target)


def kept_out(repo, event, head="HEAD"):
    """Return the refusal of a commit or push that holds the records folder, whoever makes it, as a list."""
    root = loop_paths.production_root(repo)
    if not root or event not in ("commit", "push", "pr"):
        return []
    own = any(same(os.path.dirname(one), main_root(root)) for one in places())
    if event == "commit":
        raw = git(root, "diff", "--cached", "--raw", "--no-renames", "--diff-filter=d", "--", FOLDER, check=False)
        rows = [line.split() for line in (raw or "").splitlines()]
        held = bool(rows) and (own or any(row[1:2] == ["160000"] for row in rows))
        return [STAGED.format(folder=FOLDER)] if held else []
    held = own and (git(root, "ls-tree", "--full-tree", head, "--", FOLDER, check=False) or "").strip()
    return [PUSHED.format(folder=FOLDER)] if held else []


def held_names(place):
    """Return the names of every file and folder of the records, the folder's own too; None when they are too many."""
    found = {FOLDER}
    for _, folders, files in os.walk(place):
        found.update(folders, files)
        if len(found) > MOST:
            return None
    return found


def after_find(tokens, folder, specs):
    """Return (the refusals, the specs repos still to be judged) of a find that acts on a tree the records lie in: it
    passes when its tests, all before the first action, leave the records and the folders above them out."""
    if reads_only(tokens) or not any(token in ACTS for token in tokens[1:]):
        return [], specs
    roots = find_roots(tokens) or ["."]
    found, left = [], list(specs)
    for place in places(specs):
        above = [root for root in roots if below(place, os.path.join(folder, os.path.expanduser(root)))]
        within = [root for root in roots if root not in above and (
            inside(os.path.realpath(os.path.join(folder, root)), place)
            or same(os.path.realpath(os.path.join(folder, root)), place))]
        if within or not above:
            continue
        left.remove(place)
        if not all(spared(tokens, root, folder, place) for root in above):
            found = [FOUND.format(folder=FOLDER)]
    return found, left


def spared(tokens, root, folder, place):
    """Say whether a find from this root changes nothing of the records: read from its own tests, never run."""
    first = next(index for index, token in enumerate(tokens) if token in ACTS)
    tests, act = tokens[tokens.index(root) + 1 if root in tokens else 1:first], tokens[first]
    held = held_names(place)
    between = os.path.relpath(os.path.dirname(place), os.path.realpath(os.path.join(folder, root))).split(os.sep)
    above = {os.path.basename(root.rstrip("/")) or root, *between}
    prune = ["-path", f"{root.rstrip('/')}/{FOLDER}", "-prune"] if between == ["."] else None
    if prune and tests[:3] == prune and tests[3:4] and tests[3] in ("-o", "-or") and act != "-delete" \
            and "-depth" not in tests:
        tests, held = tests[4:], set()
    if held is None or any(token in JOINS for token in tests):
        return False
    folders_too, index = True, 0
    while index < len(tests):
        token, value = tests[index], tests[index + 1] if index + 1 < len(tests) else ""
        negated = token in ("!", "-not", "\\!")
        if negated:
            if value == "-path" and tests[index + 2:index + 3] == [f"{root.rstrip('/')}/{FOLDER}/*"] \
                    and between == ["."]:
                held = held & {FOLDER}
            index += 3
            continue
        if token == "-type" and value == "f":
            folders_too = False
        if token in ("-name", "-iname") and PLAIN_NAME.match(value):
            low = str.lower if token == "-iname" else str
            held = {name for name in held if fnmatch.fnmatchcase(low(name), low(value))}
            above = {name for name in above if fnmatch.fnmatchcase(low(name), low(value))}
        index += 1
    if not folders_too:
        above = set()
        held = held - {FOLDER}
    return not held and (act == "-delete" or not above)


def apart(word, folder, files):
    """Return the loop's files without those inside a project that this glob or built word cannot reach from its
    folder: only a part that spells a leading dot takes a hidden folder, and an empty start says nothing."""
    hidden = [part for part in re.split(r"[/\\]", word) if part.startswith(".") and part not in (".", "..")]
    literal = [re.split(r"[$`*?\[]", part)[0] for part in hidden]
    if any(fnmatch.fnmatch(FOLDER, part) or FOLDER.startswith(start) for part, start in zip(hidden, literal)):
        return files
    here = os.path.realpath(folder)
    away = [os.path.normcase(one) + os.sep for one in places() if not inside(here, one) and not same(here, one)]
    return [file for file in files if not file.startswith(tuple(away))] if away else files


def dots(tokens, line):
    """Return the refusal of a line that has a plain * take hidden folders too and changes what a * names."""
    given = "dotglob" in tokens and ("-s" in tokens or "-O" in tokens) or tokens[0].startswith("GLOBIGNORE=")
    return [DOTS.format(folder=FOLDER)] if given and TOPS.search(line) and places() else []
