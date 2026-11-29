"""Gate differential harness oracle, the local ref and config rules: update-ref, branch, config, fetch --refmap.

Each is judged from the argv by the rule the gate documents (gate-layers.md), with git's own reading of the words:
a partial ref heads/x is refs/heads/x, git config writes the last --file it is given.
"""
import os
import re

LOOP = re.compile(r"^loop/\d+-")
RUNS = re.compile(r"^(?:core\.(?:sshcommand|fsmonitor|pager|editor|askpass|gitproxy)|sequence\.editor|diff\.external|"
                  r"diff\..+\.(?:textconv|command)|merge\..+\.driver|credential(?:\..+)?\.helper|"
                  r"filter\..+\.(?:clean|smudge|process)|gpg(?:\..+)?\.program|pager\..+)$", re.IGNORECASE)
IDENTITY = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|core\.worktree|url\..+\.(?:pushinsteadof|insteadof)|"
                      r"remote\.pushdefault|branch\..+\.(?:pushremote|remote)|include\.path|includeif\..+\.path)$",
                      re.IGNORECASE)
READS = ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list", "--show-origin", "--show-scope",
         "--unset", "--unset-all", "--name-only", "-z", "--null", "--type", "--bool", "--int", "--path")
SCOPES = ("--blob",)  # --global and --system configure this repo too; only a --file elsewhere passes


def branch_name(ref):
    """Return the branch a ref names as git expands it (refs/heads/x and heads/x are x), else the ref itself."""
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def guarded(name, fx):
    """Say whether a branch name is the default branch or a loop branch."""
    return name == fx["default"] or bool(LOOP.match(name))


def judge(word, rest, folder, fx):
    """Return what makes an update-ref, branch or config call refusable in the known repo (fx's loop branch)."""
    plain = [token for token in rest if not token.startswith("-")]
    if word == "update-ref":
        if "--stdin" in rest:
            return ["update-ref --stdin"]
        ref = fx["branch"] if plain[:1] == ["HEAD"] else plain[0][len("refs/heads/"):] if plain and plain[
            0].startswith("refs/heads/") else None
        return [f"update-ref moves {ref}"] if ref and guarded(ref, fx) else []
    if word == "branch":
        flags = "".join(token[1:] for token in rest if re.match(r"^-[a-zA-Z]+$", token))
        long = set(rest)
        if not (set(flags) & set("fmMcC") or long & {"--force", "--move", "--copy"}) or not plain:
            return []
        onto = plain[0] if "f" in flags or "--force" in long else plain[-1]
        return [f"branch moves {onto}"] if guarded(onto, fx) else []
    if word == "config":
        return config(rest, plain, folder, fx)
    return []


def config(rest, plain, folder, fx):
    """Judge a git config write: a key that names where the repo pushes, or a command git runs, in its own config."""
    named, plain, at = None, [], 0
    while at < len(rest):
        token = rest[at]
        if token.startswith("--file="):
            named = token.split("=", 1)[1]
        elif token in ("-f", "--file", "--type", "--default", "--comment", "--blob") and at + 1 < len(rest):
            named = rest[at + 1] if token in ("-f", "--file") else named
            at += 1
        elif not token.startswith("-"):
            plain.append(token)
        at += 1
    if any(token in SCOPES for token in rest) or set(rest) & set(READS) or len(plain) < 2:
        return []
    own = os.path.realpath(os.path.join(fx["prod"], ".git", "config"))
    if named is not None and os.path.realpath(os.path.join(folder, named)) != own:
        return []
    key = plain[0]
    return [f"config {key} in the repo's own config"] if RUNS.match(key) or IDENTITY.match(key) else []


def refmap(flags):
    """Say whether a fetch or pull gives --refmap, which the gate refuses unread in a known repo."""
    return any(flag == "refmap" and not unset for flag, _, unset in flags)
