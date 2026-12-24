"""A lean run's commit of named paths: what it takes, and that a person's file from before the run is not in it."""
import os

from gate_base import (
    BRACES, COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, git, names, secret_paths, secret_refusal,
)
from gate_gitrepo_commits import PLAIN_LONG, PLAIN_SHORT
from loop_md import clean_text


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


def persons_files(repo, folder, taken, staged, adding):
    """Refuse a commit that would take a file that was the person's before the run."""
    import lean_kept  # here: it reads the facts' parts, which only a lean run needs

    theirs = lean_kept.theirs(folder, os.path.join(folder, ".run"))
    if taken is None:
        taken = set() if staged else set(adding)
        for cached in (("--cached",),) if staged else (("--cached",), ()):
            taken.update(names(git(repo, "diff", *cached, "--name-only", "--no-renames", "-z", "HEAD")))
    hit = sorted(theirs & set(taken))
    return [f"lean: {', '.join(clean_text(name) for name in hit[:5])} was the person's before the run and this commit "
            "would take it; commit with the line `next` printed (git add -- FILES && git commit ... -- FILES)"] \
        if hit else []
