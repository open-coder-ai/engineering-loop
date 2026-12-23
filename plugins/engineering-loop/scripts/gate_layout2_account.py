"""Gate layout 2: the person's own git config and the git flags that reach the network (H5 split of gate_layout2.py)."""
import os
import re

import gate_config
import gate_trust

from gate_layout2_base import inside, program_of
from gate_once import once, place_reading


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
    key = ("account", place_reading(), os.environ.get("GIT_CONFIG_GLOBAL"), os.environ.get("XDG_CONFIG_HOME"))
    return list(once(key, resolved_account_places))


def resolved_account_places():
    """Return account_places' answer, looked up afresh."""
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
        bad = [flag for flag in flags if spelled_long(flag, refused) or short_cluster(flag, "fptuP", "jo")]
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
