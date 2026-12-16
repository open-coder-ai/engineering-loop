"""Gate rules for specs layout 2 and for the per-line grant folder: what a feature session may reach and write.

Layout 2 puts a project's files at [project]/[split]/ and [project]/[split]/[feature]/ (loop_paths). A feature session
works in its own checkout and its own feature folder; these rules keep it there. The grant folder holds the person's
one-use grants (person_step.GRANT_DIR): no command or file tool reads or writes it. Best effort, as the gate is
(gate-layers.md): a path built at run time, or a file read by the Read tool, is not seen.
"""
import glob
import os
import re

import gate_folders
import loop_paths
import person_step

from gate_layout2_base import (  # noqa: F401
    WORK, STATE, FEATURE_STATE, SPLIT_SETTINGS, OTHER_FILES, GRANT_REFUSAL, REACH_REFUSAL, BUILT, same, inside,
    grant_folder, in_grants, grant_refusal, grant_ids, quoted, anchors, spelled, names_only, program_of, own_root,
    work_folder, SAFE_HOME_PROGRAMS, LAUNCHERS, homes)
from gate_layout2_state import (  # noqa: F401
    is_layout2, parts_of, state_file, split_settings, names_of_project, name_in_use, own_folder, state_names,
    split_names, project_files, split_records, ITEM_KEYS, parse_item, content_of, lock_untouched, loop_names)
from gate_layout2_specs import (  # noqa: F401
    SPECS_READS, SPECS_WRITES, BRANCH_LISTING, is_specs_repo, checkout_feature, SPECS_COMMAND_REFUSAL,
    CONFIG_READS, reads_config, INIT_WORDS, in_specs, specs_command_refusal, GIT_FOLDER, GIT_REFUSAL, NESTED_REFUSAL,
    specs_git_refusal, SPECS_GIT_READERS, SPECS_GIT_NAMED, EXEC_ACTS, WRITING_ACTS, reads_only)
from gate_layout2_account import (  # noqa: F401
    ACCOUNT_REFUSAL, ACCOUNT_GIT_REFUSAL, account_places, in_account_config, account_refusal, IDENTITY_KEYS,
    GLOBAL_NAMES, written_global, account_git_config, spelled_long, short_cluster, network_or_pager)
from gate_layout2_verify import (  # noqa: F401
    VERIFY_MARKER, VERIFY_INTO, VERIFY_EXTRACT, VERIFY_REMOVE, COPIERS, UNPACKERS, UNPACK_FLAG, TARGET_FLAGS,
    REMOVERS, TREE_LIMIT, verify_places, recorded_checkouts, holds_repo, unpacks, unpack_target, find_reaches_git,
    find_roots)
from gate_layout2_home import (  # noqa: F401
    RECURSIVE_PROGRAMS, RECURSIVE_FLAGGED, SEARCHERS, FIND_ACTS, RECURSIVE_FLAG, ARCHIVE_FLAG, HOME_ASSIGN,
    HOME_UNSET, HOME_REFUSAL, HOME_WORD_REFUSAL, recursion, STEP_SCRIPT, HOME_VARIABLE, COMPUTED_NAME, LOOP_NAME,
    NAME_VERBS, EXPANSION_OF_HOME, home_override)


GLOB = re.compile(r"[*?\[]")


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


def data_reaching(word, folder, wanted, contains):
    """Return the word (as a list) when program text names a wanted place: it holds one of `contains`, or a part of it,
    split at spaces and not a glob or a lone slash, resolves to a wanted path."""
    if any(place in word for place in contains):
        return [word]
    parts = [part for part in word.split() if not GLOB.search(part) and not re.fullmatch(r"[/\\]+", part)]
    return [word] if any(wanted(path) for part in parts for path in names_of(part, folder)) else []


def words_reaching(tokens, text, folder, wanted, built=None, unbounded_ok=False, skip=None, contains=(), covered=(),
                   data=()):
    """Return the words of a simple command (its tokens, and what is quoted in its text) that name a path wanted takes.

    wanted(path) is asked of every resolved path a word names, a glob's matches on disk included. A word a variable
    or a substitution builds cannot be resolved; it counts when `built` (a pattern) finds the place it would go in it.
    A glob with more than GLOB_LIMIT matches counts when the folder it starts in is, or holds, a guarded place
    (anchors), unless the command only looks at names (unbounded_ok) or skip(that folder) says it is not a risk.
    A word is read with $PWD as the command's folder, and counts when its text holds one of `contains` (a protected
    path written inside a longer word, or after a variable). A word in `covered` is judged elsewhere, where its own
    command runs, and is left out here. A word in `data` is the program text or pattern of a sed, awk or grep command
    (gate_programtext): it is no path, so a glob in it (the `.*` of a regex) is not matched on disk and a lone slash
    (awk -F/) is no folder; a path it spells (`w /a/b`, one it holds fused or glued) is still judged.
    """
    hit = []
    for word in dict.fromkeys([*tokens, *quoted(text)]):
        if word in covered:
            continue
        if word in data:
            hit += data_reaching(word, folder, wanted, contains)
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


def grant_words(tokens, text, folder, how="a command", covered=(), data=()):
    """Return the refusal for a simple command whose words name the grant folder or a file in it."""
    named = re.compile(rf"(?:^|[/\\]){re.escape(person_step.GRANT_DIR)}(?:[/\\]|$)", re.IGNORECASE)
    hit = words_reaching(tokens, text, folder, in_grants, named, unbounded_ok=names_only(tokens),
                         contains=[grant_folder()], skip=lambda path: inside(path, work_folder()), covered=covered,
                         data=data)
    return [GRANT_REFUSAL.format(place=word, how=how) for word in hit[:1]]


def reach_findings(tokens, text, folder, own, how="a command", covered=(), data=()):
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
                         skip=lambda path: inside(path, mine), covered=covered, data=data)
    return found + [REACH_REFUSAL.format(word=word, other=names_of(word, folder)[0], work=work, how=how)
                    for word in hit[:1]]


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


def account_named(tokens, text, folder, how="a command", data=()):
    """Return the refusal for a simple command that is not a plain reader and names the account's git config, or
    runs in its folder: a write (a redirect, tee, cp, mv, sed -i, an editor, an archive) by any word."""
    if not tokens or reads_only(tokens):
        return []
    program = program_of(tokens)
    if program in LAUNCHERS or program.startswith("<") or program == "git":
        return []
    places = account_places()
    hit = words_reaching(tokens[1:], text, folder, in_account_config, contains=places, data=data)
    if not hit and in_account_config(os.path.realpath(folder)):
        hit = ["the command's folder"]
    return [ACCOUNT_REFUSAL.format(word=word, program=program, how=how) for word in hit[:1]]


def specs_git_named(tokens, text, folder, specs, how="a command", data=()):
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

    hit = words_reaching(tokens[1:], text, folder, in_git, contains=gits, data=data)
    if not hit and in_git(os.path.realpath(folder)):
        hit = ["the command's folder"]
    return [SPECS_GIT_NAMED.format(word=word, program=program, how=how) for word in hit[:1]]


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


HOME_NAMED_REFUSAL = ("loop settings: {word} is the loop's home or a folder above it, which holds the person's grants; "
                      "{program} is not one of the few commands that only look at a folder's name ({how}).")


def home_named(tokens, folder, how="a command", data=()):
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
    hit = words_reaching(tokens[1:], "", folder, wanted, skip=lambda path: inside(path, work_folder()),
                         data=data)
    place = os.path.realpath(folder)
    if not hit and any(inside(place, home) for home in places) and not inside(place, work_folder()) \
            and not any(inside(place, specs) for specs in gate_folders.known_specs()):
        hit = ["the command's folder"]  # `cd <home> && rg x` reads the grants with no word naming the home
    return [HOME_NAMED_REFUSAL.format(word=word, program=program, how=how) for word in hit[:1]]

