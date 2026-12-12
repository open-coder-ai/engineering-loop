"""The texts, patterns and one reader the git rules of the loop gate's judge share."""
import re


PERMISSION_PROGRAMS = ("chmod", "chattr", "chown", "chgrp", "setfacl")  # change who may read or write a file
HOME_PERMISSION_REFUSAL = ("loop settings: {how} {word} can change, remove or make unreadable the loop's home or a "
                           "file in it: its records, the baseline of protected git settings, its lock and the "
                           "marker folder are not changed, removed or made immutable by a session.")
HOME_GIT_REFUSAL = ("loop settings: git {word} in the loop's home ({place}) is refused: the home holds the driver's "
                    "records and the person's links, it is not a repository, and a git command run in it or on a "
                    "path in it (init, clean, checkout, reset, stash) can remove them. A specs repo kept in the "
                    "home (its specs folder, or one loop_paths.py set saved) is a repository, and git there passes.")


LINK_TO_REFUSAL = ("loop settings: ln {name} makes a second name for {what}. The gate judges a path by the file it "
                   "names when the command is read, so a removal or a write through a link made in the same line "
                   "would not be seen: a link to the loop's home, a driver's record, a project's folder in the specs "
                   "repo or the files git keeps its refs in is refused.")


PUSH_CONFIG = re.compile(r"^(?:remote\..+\.(?:push|mirror)|push\.default)$", re.IGNORECASE)


FETCH_CONFIG = re.compile(r"^remote\.(.+)\.fetch$", re.IGNORECASE)


FETCH_CONFIG_REFUSAL = ("git config or git -c of remote.<name>.fetch to a refspec that is not the remote's own "
                        "branches into refs/remotes/<name>/: it could write the base of a run (origin/main) from "
                        "another ref, so only a person sets it.")


def forged_fetch(key, value):
    """Say whether remote.<name>.fetch set to value could write a remote-tracking ref from other than its own branch.

    The honest forms are refs/heads/*:refs/remotes/<name>/* and refs/heads/<b>:refs/remotes/<name>/<b>; a refspec that
    writes elsewhere than refs/remotes/ is no remote-tracking ref (other rules judge it). A value that is not text
    (None: set from the environment, or built at run time) cannot be read, so it counts."""
    found = FETCH_CONFIG.match(key)
    if not found:
        return False
    if value is None:
        return True
    source, colon, destination = value.lstrip("+").partition(":")
    wanted = f"refs/remotes/{found.group(1)}/"
    branch = destination[len(wanted):]
    if destination.startswith(wanted) and source == f"refs/heads/{branch}" and (branch == "*" or "*" not in branch):
        return False  # the remote's own branches, written as the key itself names the remote
    return bool(re.search(r"[$`\\]", value) or colon and destination.startswith(("refs/remotes/", "remotes/")))


PUSH_CONFIG_REFUSAL = ("git config of remote.<name>.push, remote.<name>.mirror or push.default: what a push with no "
                       "refspec sends may only be changed by a person.")


BOUNDARY_KEY = re.compile(r"^(?:url\..*|remote\..*|include\..*|includeif\..*|branch\..*\.(?:push)?remote"
                          r"|core\.sshcommand|credential\..*|http\..*proxy)$", re.IGNORECASE)


UNRESOLVED_REFUSAL = ("{word} is written by {how}, and the gate cannot tell where it points (a variable, a "
                      "substitution "
                      "or a built word); this line is in, or names, a specs repo, the loop's home or the grants "
                      "folder, so it is refused. Write the path out plainly.")


CONFIG_UNREAD_REFUSAL = ("git config: the word {word} of its options or key is built at run time (a variable, a "
                         "substitution, a glob or a brace), so the gate cannot tell which setting it writes, core.bare "
                         "among them. Write the option and the key out; a variable in the value is fine.")


CONFIG_ENV_REFUSAL = ("git config {scope} core.bare with {name} set in the same command writes a file the gate does "
                      "not read, and may set core.bare in a loop repo: only a person sets it.")


CONFIG_SCOPE_ENV = {"global": "GIT_CONFIG_GLOBAL", "system": "GIT_CONFIG_SYSTEM"}


CONFIG_IFS_REFUSAL = ("git config could not be read: the command line changes IFS and expands a word without quotes, "
                      "so bash may split that word anywhere (core.bare among the keys it can name). Quote the "
                      "expansion or leave IFS alone; a plain read is not refused.")


SUBCOMMAND_REFUSAL = ("git {word} could not be read: its subcommand is built at run time and IFS is changed, or its "
                      "words name core.bare, so it may be a config write the gate guards. Write the subcommand out.")


NOT_RESOLVED_REFUSAL = ("git {word} could not be read: its subcommand is built from a variable this command line "
                        "assigns (an operator, an array, $@ or a glob the gate does not resolve), so it may be config. "
                        "Write the subcommand out.")


SETTINGS_REFUSAL = ("git config --global, --system or an include path: the loop's git settings may only be changed "
                    "by a person")

