"""The test approver's rules for a git command line."""
import re

from approver_cmds import UNKNOWN, abbrev, positionals, short_flags

READ_ONLY_GIT = {"status", "log", "diff", "show", "ls-files", "ls-remote", "ls-tree", "rev-parse", "rev-list",
                 "describe", "blame", "grep", "cat-file", "shortlog", "merge-base", "name-rev", "for-each-ref",
                 "show-ref", "version", "help", "check-ignore", "var", "diff-tree", "diff-index", "count-objects"}
GIT_GLOBAL_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"}
CLONE_VALUE = {"-b", "--branch", "--depth", "-o", "--origin", "--reference", "--separate-git-dir", "-c", "--config",
               "-j", "--jobs", "--filter", "--template", "-u", "--upload-pack", "--server-option", "--shallow-since"}
PUSH_KEY = re.compile(r"^remote\.[^=]*\.(?:push|mirror)$", re.I)
UNREADABLE_KEY = re.compile(r"^(?:alias\..*|url\..*|remote\.[^=]*\.(?:pushurl|url|proxy)|core\.(?:sshcommand|hookspath|"
                            r"fsmonitor|pager|editor|askpass)|credential.*|include.*|sequence\.editor|"
                            r"gpg\.program|diff\.external|http\..*)$", re.I)
CONFIG_WRITE_FLAGS = ("--add", "--replace-all", "--unset", "--unset-all", "--edit", "-e", "--rename-section",
                      "--remove-section")
NET_GIT = {"push", "remote", "clone", "fetch", "pull", "ls-remote", "submodule", "send-pack", "http-push",
           "fetch-pack", "archive"}

PUSHERS = {"push", "send-pack", "http-push"}
FORCE_LONG = ("--force", "--force-with-lease", "--force-if-includes")
DELETE_LONG = ("--delete", "--mirror", "--prune")
HOSTS_OK = {"github.com", "www.github.com"}
URL_HOST = re.compile(r"^(?:[\w+.-]+://(?:[^/@]*@)?([^/:]+)|[\w.-]+@([\w.-]+):)")


def config_key(key, writing):
    """Return a Problem when setting this git config key could force-push, delete, or hide where a push goes."""
    if PUSH_KEY.match(key):
        return "force-push", f"setting {key} can make a plain push force or mirror"
    if writing and UNREADABLE_KEY.match(key):
        return "unanalyzable", f"setting {key} changes what a later git command does, so it cannot be judged"
    return None
def foreign_host(word):
    """Return the host of a git address word when it is not github.com, else None."""
    found = URL_HOST.match(word)
    host = ((found.group(1) or found.group(2)).lower().rstrip(".")) if found else ""
    return host if host and host not in HOSTS_OK else None


def output_targets(sub, rest):
    """Return the files a git command is told to write with its own output options."""
    found = []
    for index, word in enumerate(rest):
        head, equal, value = word.partition("=")
        if head in ("--output", "--output-directory") or (head == "-o" and sub in ("archive", "format-patch")):
            if equal:
                found.append(value)
            elif index + 1 < len(rest):
                found.append(rest[index + 1])
        elif word.startswith("-o") and len(word) > 2 and sub in ("archive", "format-patch"):
            found.append(word[2:])
    if sub == "bundle" and rest[:1] == ["create"]:
        found += positionals(rest[1:])[:1]
    return found


def git_rules(words, cfg):
    """Return a Problem for a git command line, or None."""
    sub, index, places = None, 1, []
    while index < len(words):
        word = words[index]
        head = word.split("=")[0]
        if word == "-c" and index + 1 < len(words) or head == "--config-env":
            setting = words[index + 1] if word == "-c" else word.partition("=")[2] or (
                words[index + 1] if index + 1 < len(words) else "")
            if UNKNOWN.search(setting):
                return "unanalyzable", "a git -c setting holds a word only known at run time"
            bad = config_key(setting.split("=", 1)[0], True)
            if bad:
                return bad
            index += 2 if word == "-c" or "=" not in word else 1
        elif head == "--git-dir":
            return "unanalyzable", "--git-dir points git at other config, so what it reads cannot be judged"
        elif head in GIT_GLOBAL_VALUE:
            places.append(words[index + 1] if "=" not in word and index + 1 < len(words) else word.split("=", 1)[-1])
            index += 1 if "=" in word else 2
        elif word.startswith("-"):
            index += 1
        else:
            sub = word
            break
    rest = words[index + 1:]
    if sub is None:
        return None
    if sub not in READ_ONLY_GIT:
        for place in places or ["."]:  # no -C: the repository is the one the working folder is in
            why = cfg.writable(place, git=False)
            if why:
                return "write-outside-root", f"git {sub} would change a repository: {why}"
    flags = short_flags(rest)
    if sub in ("init", "clone") and any(abbrev(w, ("--template",), 4) for w in rest):
        return "unanalyzable", "a template can install hooks (code git runs later), so it is not judged"
    if sub in NET_GIT:
        if any(UNKNOWN.search(w) for w in rest):
            return "unanalyzable", f"git {sub} has a word only known at run time ($ or a backtick)"
        for word in rest:
            host = foreign_host(word)
            if host:
                return "repo-not-listed", f"{host} is not github.com, so the repository cannot be matched to the list"
    if sub in PUSHERS:
        if any(abbrev(w, FORCE_LONG) for w in rest) or "f" in flags or any(
                w.startswith("+") or ":+" in w for w in positionals(rest)):
            return "force-push", "a force push is refused"
        if any(abbrev(w, DELETE_LONG) for w in rest) or "d" in flags or any(
                w.startswith(":") for w in positionals(rest)):
            return "delete", "a push that deletes a branch is refused"
    if sub == "branch" and (any(abbrev(w, ("--delete",)) for w in rest) or flags & {"d", "D"}):
        return "delete", "deleting a branch is refused"
    if sub == "update-ref" and "-d" in rest:
        return "delete", "deleting a ref is refused"
    if sub == "remote" and any(abbrev(w, ("--mirror",)) for w in rest):
        return "force-push", "a mirror remote pushes every ref, deletions and forced updates included"
    valued = {"--file", "-f", "--blob", "--type", "--default"}
    if sub == "config":
        given = [w for w in positionals(rest, valued) if w != "--"]
        writing = any(w in rest for w in CONFIG_WRITE_FLAGS) or len(given) > 1
        if given[:1] in (["set"], ["unset"], ["add"], ["replace-all"], ["edit"]):
            writing, given = True, given[1:]
        elif given[:1] in (["get"], ["list"]):
            writing, given = False, given[1:]
        bad = config_key(given[0], True) if given and writing else None
        if bad:
            return bad
        if any(abbrev(w, ("--show-origin",), 7) for w in rest):
            return "credentials", "--show-origin lists the files git read its settings from"
        if any(abbrev(w, ("--global", "--system")) for w in rest) and not any(
                w in rest for w in ("--get", "--get-all", "--get-regexp", "--list", "-l")):
            return "write-outside-root", "git config --global or --system writes outside the test root"
    targets = output_targets(sub, rest)
    for index, word in enumerate(rest):
        head, equal, value = word.partition("=")
        if head == "--separate-git-dir":
            targets.append(value if equal else (rest[index + 1] if index + 1 < len(rest) else ""))
        elif sub == "config" and re.match(r"^-f.", word):
            targets.append(word[2:])
    if sub == "clone":
        targets += positionals(rest, CLONE_VALUE)[1:2]
    elif sub == "init":
        targets += positionals(rest, {"--template", "-b", "--initial-branch", "--separate-git-dir"})[:1]
    elif sub == "worktree" and rest[:1] == ["add"]:
        targets += positionals(rest[1:], {"-b", "-B", "--reason"})[:1]
    elif sub == "config":
        for index, word in enumerate(rest):
            if word in ("--file", "-f") and index + 1 < len(rest):
                targets.append(rest[index + 1])
            elif word.startswith("--file="):
                targets.append(word.split("=", 1)[1])
    for target in targets:
        why = cfg.writable(target)
        if why:
            return "write-outside-root", f"git {sub}: {why}"
    return None
