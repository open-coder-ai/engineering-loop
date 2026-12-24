"""The loop gate's rules for a lean run: the record's facts stand where the approved brief and the tests lock do."""
import os
import re

import lean_points
import lean_record
from gate_base import (
    BRACES, COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, CannotCheck, git, names, secret_paths, secret_refusal,
)
from gate_gitrepo_commits import PLAIN_LONG, PLAIN_SHORT
from guard_checks.base import ChangedFile, data
from guard_checks.gitchange import changed_files as between
from guard_checks.gitchange import stripped
from loop_md import clean_text, is_build_output, tracked_at
from quick_build import ADDING, blob, on_disk  # moves here when the small path goes: gate_gitrepo_paths fills ADDING

LEAK_PACK = {"checks": ["secrets/credential-pattern", "secrets/secret-file-name"], "mode": "enforce",
             "unscanned": "fail"}
UNREAD = ("lean: this change touches security and no reader has read this tree; a person may accept that "
          "(lean_record.py accept-row, row not-read)")
NO_FACTS = "lean: there are no facts for this run yet; run `lean_step.py next`, which takes them"


def anonymous(line):
    """Return a marker line without its ids, so an older block's marker counts as this one's."""
    return re.sub(r"[0-9a-f]{40,64}", "#", line.strip())


def hidden(before):
    """Say whether the text ahead of the block opens a comment, a code fence or a folded part it does not close."""
    before = re.sub(r"(?s)<!--.*?-->", "", before)
    opened = any(len(re.findall(rf"(?i)<{tag}\b", before)) > len(re.findall(rf"(?i)</{tag}\s*>", before))
                 for tag in ("details", "pre", "code", "template", "script", "style"))
    return "<!--" in before or opened or len(re.findall(r"(?m)^ {0,3}(?:```|~~~)", before)) % 2 == 1


def holds(text, block):
    """Say whether the body holds the end block once, unchanged, at a line's start and in sight."""
    text, block = text.replace("\r\n", "\n"), block.replace("\r\n", "\n").strip()
    if not block or text.count(block) != 1:
        return False
    lines = [anonymous(line) for line in text.split("\n")]
    ends = block.split("\n")[0], block.split("\n")[-1]
    at = text.index(block)
    return all(lines.count(anonymous(end)) == 1 for end in ends) and text[at - 1:at] in ("", "\n") \
        and not hidden(text[:at])


def asked(check):
    """Return check()'s answer; a record or a part that cannot be read is "could not check", never a pass."""
    try:
        return check()
    except SystemExit as error:
        raise CannotCheck("the lean run's record in the loop's home could not be read") from error
    except CannotCheck:
        raise
    except Exception as error:  # noqa: BLE001 - facts of another shape, a missing part: nothing was checked
        raise CannotCheck(f"the lean run could not be checked ({type(error).__name__}: {error})") from error


def lean_run(folder):
    """Say whether the spec folder is a lean run."""
    return bool(folder) and asked(lambda: lean_record.is_lean(folder))


def rule_lean_mixed(folder, item):
    """Refuse a lean run whose folder is also another kind of run."""
    other = asked(lambda: lean_record.mixed(folder)) + (["item.json"] if item else [])
    return [f"lean: the run folder also holds another run ({', '.join(dict.fromkeys(other))}); the two never mix. "
            "Start again under another name; the branch stays."] if other else []


def points_findings(folder):
    """Refuse a run whose points.md is not the one its builder was chosen for."""
    record = asked(lambda: lean_record.entry(folder))
    if "points_sha256" not in record:
        return ["lean: no builder is chosen yet (the points come first); run `lean_step.py next`"]
    if not record["points_sha256"] or record["points_sha256"] != lean_record.points_digest(folder):
        return ["lean: points.md changed after the builder was chosen; put it back as it was (a new wish of the "
                "person: `lean_step.py next <name> --wish`)"]
    return []


def leaks(change):
    """Return where the change adds a secret-shaped value or a secret-named file: place and message, not the value."""
    import guard_scan  # here, not at the top: guard_scan's checks import the gate, which imports this module

    return [f"lean: {clean_text(item.file)}:{item.line}: {item.message}"
            for item in guard_scan.scan(change, LEAK_PACK)]


def changed_row(name, old, new):
    """Return one pending file as the secret checks read it."""
    kind = "added" if old is None else "deleted" if new is None else "modified"
    if new is not None and len(new) > data("limits.json")["max_bytes"]:
        return ChangedFile(name, None, None, kind, skipped="too-large")
    text = [None if raw is None else raw.decode("utf-8", errors="replace") for raw in (old, new)]
    wide = any(raw is not None and b"\0" in raw for raw in (old, new))
    return ChangedFile(name, text[0], text[1], kind, extra=((stripped(old), stripped(new)),) if wide else ())


def named(folder):
    """Return the files the points name as the run's own, but none named as a secret: that one is never the run's."""
    try:
        with open(lean_record.points_path(folder), encoding="utf-8", errors="replace") as handle:
            found = lean_points.named_files(handle.read())
    except FileNotFoundError:
        return set()
    return found - set(secret_paths(sorted(found)))


def pending_leaks(repo, folder, files, staged):
    """Return the leaks of what this commit takes: tracked and staged changes, what its git add stages, and the files
    the points name; a person's other untracked files are not read."""
    own = set(ADDING) | named(folder)
    for cached in ((), ("--cached",)):
        out = git(repo, "diff", *cached, "--name-only", "--no-renames", "--ignore-submodules=dirty", "-z", "HEAD")
        own.update(name for name in out.split("\0") if name)
    held = tracked_at(repo)
    names = sorted(name for name in files if name in own and not is_build_output(name, tracked=held))
    return leaks([changed_row(name, blob(repo, f"HEAD:{name}"),
                              blob(repo, f":{name}") if staged else on_disk(repo, name)) for name in names])


LIMITS = {"commit": "no commit", "push": "no push", "pr": "no pull request", "merge": "no pull request"}


def rule_lean_limit(folder, event, agent):
    """Refuse an agent's commit, push or pull request that the person's request forbade for this run."""
    points = asked(lambda: lean_record.get(folder, "points"))
    limits = (points.get("limits") if isinstance(points, dict) else None) or []
    return [f"lean: the request says {LIMITS[event]}, so this run does not do that; a new wish changes it"] \
        if agent and LIMITS.get(event) in limits else []


def only_paths(args):
    """Return the paths of a git commit that takes exactly those, else None (the index, -a, -i, --amend, unread)."""
    paths, index = [], 0
    while index < len(args):
        token, index = args[index], index + 1
        if token == "--":
            paths += args[index:]
            break
        if token.startswith("--"):
            flag, equals, _ = token.partition("=")
            if flag not in PLAIN_LONG:
                return None
            index += 1 if not equals and flag in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            at = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            if any(letter not in PLAIN_SHORT for letter in letters[:at]) or at is not None and letters[at] not in "mF":
                return None
            index += 1 if at is not None and at == len(letters) - 1 else 0
        else:
            paths.append(token)
    return paths if paths and not any(EXPANSION.search(path) or BRACES.search(path) for path in paths) else None


def taken_by(repo, only):
    """Return the files a commit of named paths takes, or None when the commit takes more than named paths."""
    if only is None:
        return None
    tracked = git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--", *only, check=False)
    fresh = git(repo, "ls-files", "--others", "--exclude-standard", "--full-name", "-z", "--", *only, check=False)
    return None if tracked is None or fresh is None else sorted(set(names(tracked) + names(fresh)))


def rule_taken_names(repo, taken):
    """Refuse a secret-named file among those a commit of named paths adds; others staged are not its own."""
    added = set(names(git(repo, "ls-files", "--others", "--exclude-standard", "--full-name", "-z")))
    for cached in ((), ("--cached",)):
        added.update(names(git(repo, "diff", *cached, "--name-only", "--diff-filter=AR", "-M", "-z", "HEAD")))
    return secret_refusal(secret_paths(sorted(added & set(taken))), "would be added by this commit")


def persons_files(repo, folder, taken, staged):
    """Refuse a commit that would take a file that was the person's before the run."""
    import lean_kept  # here: it reads the facts' parts, which only a lean run needs

    theirs = lean_kept.theirs(folder, os.path.join(folder, ".run"))
    if taken is None:
        taken = set() if staged else set(ADDING)
        for cached in (("--cached",),) if staged else (("--cached",), ()):
            taken.update(names(git(repo, "diff", *cached, "--name-only", "--no-renames", "-z", "HEAD")))
    hit = sorted(theirs & set(taken))
    return [f"lean: {', '.join(clean_text(name) for name in hit[:5])} was the person's before the run and this commit "
            "would take it; commit with the line `next` printed (git add -- FILES && git commit ... -- FILES)"] \
        if hit else []


def rule_lean_commit(repo, folder, files, merge, staged, taken=None, agent=False):
    """Refuse a commit while a step before build is open, with other points, with a secret, or with the person's own
    files; taken are the files a commit of named paths takes."""
    def check():
        found = points_findings(folder)
        if lean_record.get(folder, "step") not in lean_record.BUILDING:
            found = found or ["lean: nothing is committed before the build step; run `lean_step.py next`"]
        if not merge:
            found += pending_leaks(repo, folder, files, staged and taken is None)
            found += persons_files(repo, folder, taken, staged) if agent else []
        return found
    return asked(check)


def ancestor(repo, one, other):
    """Say whether commit one is an ancestor of (or is) commit other."""
    return git(repo, "merge-base", "--is-ancestor", one, other, check=False) is not None


def tree_of(repo, head):
    """Return the tree id of a commit."""
    return git(repo, "rev-parse", "--verify", head + "^{tree}").strip().lower()


def facts_findings(repo, folder, base, head):
    """Refuse facts that are not of exactly this tree and this run, a secret, a broken old test, and whatever else
    the facts say no pull request may carry."""
    facts = lean_record.get(folder, "facts")
    if not facts:
        return [NO_FACTS]
    tree = tree_of(repo, head)
    if facts["tree"] != tree:
        return [f"lean: the facts are of tree {str(facts['tree'])[:12]}, not of what is at {head[:12]} "
                f"(tree {tree[:12]}); commit everything the run changed, then run `lean_step.py next`"]
    started = lean_record.entry(folder)["base"]
    if not (ancestor(repo, started, facts["base"]) and ancestor(repo, facts["base"], base)):
        return ["lean: the facts were taken against another base than this run's; run `lean_step.py next`"]
    found = [f"lean: a secret: {clean_text(str(one))[:200]}" for one in facts["secrets"]]
    found += [f"lean: an old test is broken: {clean_text(str(one))[:200]}" for one in facts["old_tests"]["broken"]]
    import lean_facts  # here: it is read only where a lean run is judged

    found += [f"lean: {clean_text(str(one))[:200]}" for one in lean_facts.blocking(facts, tries_left=False)]
    return list(dict.fromkeys(found))


def rule_lean_push(repo, folder, base, head):
    """Refuse a push before the end step, with other points, a secret in base..head, or facts that do not clear it."""
    def check():
        early = [] if lean_record.get(folder, "step") == lean_record.END else [
            "lean: a push and a pull request come at the end of the run; run `lean_step.py next`"]
        return early + points_findings(folder) + leaks(between(repo, base, head)[0]) \
            + facts_findings(repo, folder, base, head)
    return asked(check)


def security_signal(folder, facts):
    """Say whether the facts or the sealed points name security."""
    with open(lean_record.points_path(folder), encoding="utf-8", errors="replace") as handle:
        said = re.findall(r"(?mi)^Touches:(.*)$", handle.read())
    return "security" in facts["signals"] or any("security" in line.lower() for line in said)


def rule_lean_pr(repo, folder, head):
    """Refuse a pull request while a reader's blocking row is open or the code changed after its one look; with a
    security signal, unless a reader has read this very tree or a person accepted that none has."""
    def check():
        facts = lean_record.get(folder, "facts")
        if not facts:
            return []  # the push rule's finding
        reader, tree = lean_record.get(folder, "reader") or {}, tree_of(repo, head)
        state, signal = reader.get("state"), security_signal(folder, facts)
        if signal and state not in ("read", "not-read"):
            return ["lean: this change touches security and no reader has finished; run `lean_step.py next`"]
        stale = state == "read" and reader["tree"] != tree
        if stale and reader["looks"] < 2:
            return ["lean: the code changed after the reader looked; it looks once more (`lean_step.py next`)"]
        rows = lean_record.open_rows(folder, tree, unread=signal and (state == "not-read" or stale))
        return [UNREAD if ident == "not-read" else
                f"lean: the reader's blocking row {ident} is open: {clean_text(str(row.get('file')))}:"
                f"{clean_text(str(row.get('line')))}, {clean_text(str(row.get('says')))[:120]}; repair it, or a "
                "person accepts it (lean_record.py accept-row)" for ident, row in rows]
    return asked(check) if folder else []
