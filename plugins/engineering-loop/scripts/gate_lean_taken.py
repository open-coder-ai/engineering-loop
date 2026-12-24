"""Which files a commit of named paths takes, for the lean run's commit rules."""
import posixpath

from gate_base import BRACES, COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, git, names, secret_paths, secret_refusal
from gate_gitrepo_commits import PLAIN_LONG, PLAIN_SHORT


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
    if tracked is None or fresh is None:
        return None
    prefix = (git(repo, "rev-parse", "--show-prefix") or "").strip()  # literal names too: a file not there yet
    said = {posixpath.normpath(prefix + path) for path in only if not path.startswith(":")}
    return sorted(set(names(tracked) + names(fresh)) | said)


def rule_taken_names(repo, taken):
    """Refuse a secret-named file among those a commit of named paths adds; others staged are not its own."""
    added = set(names(git(repo, "ls-files", "--others", "--exclude-standard", "--full-name", "-z")))
    for cached in ((), ("--cached",)):
        added.update(names(git(repo, "diff", *cached, "--name-only", "--diff-filter=AR", "-M", "-z", "HEAD")))
    added.update(name for name in taken if git(repo, "cat-file", "-e", f"HEAD:{name}", check=False) is None)
    return secret_refusal(secret_paths(sorted(added & set(taken))), "would be added by this commit")
