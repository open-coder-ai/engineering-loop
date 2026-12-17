"""The test approver's rules for one command's words: git, gh, curl, and the commands that write files."""
import os
import re

from approver_paths import SILENT

Problem = tuple  # (rule name, why)
READ_ONLY_GIT = {"status", "log", "diff", "show", "ls-files", "ls-remote", "ls-tree", "rev-parse", "rev-list",
                 "describe", "blame", "grep", "cat-file", "shortlog", "merge-base", "name-rev", "for-each-ref",
                 "show-ref", "version", "help", "check-ignore", "var", "diff-tree", "diff-index", "count-objects"}
GIT_GLOBAL_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"}
CLONE_VALUE = {"-b", "--branch", "--depth", "-o", "--origin", "--reference", "--separate-git-dir", "-c", "--config",
               "-j", "--jobs", "--filter", "--template", "-u", "--upload-pack", "--server-option", "--shallow-since"}
ALL_PATHS = {"rm", "rmdir", "mkdir", "touch", "chmod", "chown", "chgrp", "truncate", "tee", "unlink", "shred", "mv"}
DEST_LAST = {"cp", "ln", "install", "rsync"}
FORCE_LONG = ("--force", "--force-with-lease", "--force-if-includes")
DELETE_METHOD = re.compile(r"^(?:-X|--method|--request)?=?DELETE$", re.I)


def positionals(words, valued=()):
    """Return the words that are not options (an option in `valued` takes the word after it)."""
    found, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in valued:
            skip = True
        elif word == "--" or not word.startswith("-") or word == "-":
            found.append(word)
    return found


def short_flags(words):
    """Return the letters of every short-option cluster in the words (`-uf` gives u and f)."""
    return {c for w in words if re.match(r"^-[A-Za-z]+$", w) for c in w[1:]}


def delete_method(words):
    """Return True when the words ask for an HTTP DELETE (-X DELETE, --method=DELETE, -XDELETE)."""
    for index, word in enumerate(words):
        if DELETE_METHOD.match(word) or (word in ("-X", "--method", "--request") and index + 1 < len(words)
                                         and words[index + 1].upper() == "DELETE"):
            return True
        if word.lower().startswith(("--method=", "--request=")) and word.split("=", 1)[1].upper() == "DELETE":
            return True
    return False


def git_rules(words, cfg):
    """Return a Problem for a git command line, or None."""
    sub, index, places = None, 1, []
    while index < len(words):
        word = words[index]
        if word.split("=")[0] in GIT_GLOBAL_VALUE:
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
        for place in places:
            why = cfg.writable(place)
            if why:
                return "write-outside-root", f"git {sub} would change a repository: {why}"
    flags = short_flags(rest)
    if sub == "push":
        if any(w.startswith(FORCE_LONG) for w in rest) or "f" in flags or any(
                w.startswith("+") for w in positionals(rest)):
            return "force-push", "a force push is refused"
        if "--delete" in rest or "d" in flags or "--mirror" in rest or "--prune" in rest or any(
                w.startswith(":") for w in positionals(rest)):
            return "delete", "a push that deletes a branch is refused"
    if sub == "branch" and ("--delete" in rest or flags & {"d", "D"}):
        return "delete", "deleting a branch is refused"
    if sub == "update-ref" and "-d" in rest:
        return "delete", "deleting a ref is refused"
    if sub == "config" and ("--global" in rest or "--system" in rest) and not any(
            w in rest for w in ("--get", "--get-all", "--get-regexp", "--list", "-l")):
        return "write-outside-root", "git config --global or --system writes outside the test root"
    targets = []
    if sub == "clone":
        found = positionals(rest, CLONE_VALUE)
        targets = found[1:2]
    elif sub == "init":
        targets = positionals(rest, {"--template", "-b", "--initial-branch", "--separate-git-dir"})[:1]
    elif sub == "worktree" and rest[:1] == ["add"]:
        targets = positionals(rest[1:], {"-b", "-B", "--reason"})[:1]
    elif sub == "config" and "--file" in rest and rest.index("--file") + 1 < len(rest):
        targets = [rest[rest.index("--file") + 1]]
    for target in targets:
        why = cfg.writable(target)
        if why:
            return "write-outside-root", f"git {sub}: {why}"
    return None


def gh_repo_word(word, cfg, create=False):
    """Return a Problem when a gh repository argument is not a listed repository."""
    word = re.sub(r"^(?:https?://)?github\.com/", "", word.strip("/"))
    if "/" in word:
        owner, name = word.split("/", 1)
        ok = cfg.repo_allowed(owner, name.split("/")[0])
    else:
        ok = word.lower() in cfg.names
    return None if ok else ("repo-not-listed", f"{word} is not a repository this test was started with")


def gh_rules(words, cfg):
    """Return a Problem for a gh command line, or None."""
    rest = words[1:]
    if delete_method(rest) and "api" in rest[:1]:
        return "delete", "a gh api DELETE is refused"
    pos = positionals(rest, {"-R", "--repo", "-X", "--method", "-f", "-F", "-H", "--header", "-q", "--jq", "-t",
                             "--template", "--input", "--hostname", "-b", "--body", "-t", "--title"})
    for index, word in enumerate(rest):
        if word in ("-R", "--repo") and index + 1 < len(rest):
            bad = gh_repo_word(rest[index + 1], cfg)
            if bad:
                return bad
        elif word.startswith("--repo="):
            bad = gh_repo_word(word[7:], cfg)
            if bad:
                return bad
    if pos[:2] == ["repo", "delete"]:
        return "delete", "deleting a repository is refused"
    if pos[:1] == ["pr"] and any(w in ("--delete-branch", "-d") for w in rest):
        return "delete", "deleting a branch is refused"
    if pos[:1] == ["repo"] and len(pos) > 2:
        return gh_repo_word(pos[2], cfg)
    if pos[:1] == ["api"] and len(pos) > 1:
        endpoint = pos[1].strip("/")
        if re.match(r"^(?:user|orgs/[^/]+)/repos$", endpoint):
            names = [w.split("=", 1)[1] for w in rest if w.startswith("name=")]
            names += [rest[i + 1].split("=", 1)[1] for i, w in enumerate(rest[:-1])
                      if w in ("-f", "-F") and rest[i + 1].startswith("name=")]
            if not names or any(n.lower() not in cfg.names for n in names):
                return "repo-not-listed", "creating a repository is allowed only for the names this test was given"
    return None


def http_rules(words, cfg):
    """Return a Problem for a curl or wget line, or None."""
    if delete_method(words[1:]):
        return "delete", "an HTTP DELETE is refused"
    for index, word in enumerate(words[1:], 1):
        value = None
        if word in ("-o", "--output", "--output-dir", "-O", "-P", "--directory-prefix") and index + 1 < len(words):
            value = words[index + 1] if word != "-O" or words[0].endswith("wget") else None
        elif word.startswith("--output="):
            value = word.split("=", 1)[1]
        why = cfg.writable(value) if value else None
        if why:
            return "write-outside-root", f"{os.path.basename(words[0])}: {why}"
    return None


def write_targets(cmd, words):
    """Return the paths a file-writing command changes, or None when the command is not one."""
    rest = words[1:]
    if cmd in ALL_PATHS:
        return positionals(rest)
    if cmd in DEST_LAST:
        for index, word in enumerate(rest):
            if word in ("-t", "--target-directory") and index + 1 < len(rest):
                return [rest[index + 1]]
        found = positionals(rest)
        return found[-1:]
    if cmd == "mktemp":
        given = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-p", "--tmpdir")]
        return given + [w for w in positionals(rest, {"-p", "--tmpdir", "-t"}) if "/" in w] or ["/tmp"]
    if cmd == "sed" and any(w.startswith("-i") or w == "--in-place" for w in rest):
        found = positionals(rest, {"-e", "-f", "--expression", "--file"})
        return found if any(w in ("-e", "-f", "--expression", "--file") for w in rest) else found[1:]
    if cmd == "dd":
        return [w[3:] for w in rest if w.startswith("of=") and w[3:] not in SILENT]
    if cmd == "unzip":
        return [rest[i + 1] for i, w in enumerate(rest[:-1]) if w == "-d"]
    if cmd == "tar":
        found = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-C", "--directory")]
        found += [w.split("=", 1)[1] for w in rest if w.startswith("--directory=")]
        if any(re.match(r"^-?[A-Za-z]*c[A-Za-z]*$", w) for w in rest[:1]):
            found += [rest[i + 1] for i, w in enumerate(rest[:-1]) if w in ("-f", "--file")]
        return found
    return None
