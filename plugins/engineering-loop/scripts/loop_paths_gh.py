"""The gh credential helper in a specs repo's git: which spellings are passed, and the config folder gh needs there."""
import os
import shlex
import shutil

GH_HELPERS = ("!gh auth git-credential", "!gh auth git-credential ")  # what `gh auth setup-git` once wrote
PASSED = []  # set once an account's gh helper was passed: git in a specs repo then gets GH_CONFIG_DIR


def same_file(path, other):
    """Say whether two paths name the same file (resolved, case-folded where the system is case-blind)."""
    try:
        return os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(other))
    except OSError:
        return False


def is_gh_helper(value):
    """Say whether a credential helper value is `gh auth git-credential`: the bare spelling, or an absolute path (what
    current `gh auth setup-git` writes, quoted or not) that resolves to the same file as the gh found on PATH. Any other
    program, a relative path, a different gh elsewhere or extra arguments are not."""
    if value in GH_HELPERS:
        return True
    if not value.startswith("!"):
        return False
    try:
        words = shlex.split(value[1:], posix=os.name != "nt")
    except ValueError:
        return False
    words = [word.strip("\"'") for word in words]
    if len(words) != 3 or words[1:] != ["auth", "git-credential"] or not os.path.isabs(words[0]):
        return False
    found = shutil.which("gh")
    return found is not None and same_file(words[0], found)


def accept_gh(value):
    """Say whether a helper value is gh's, and remember that one was passed (git then gets GH_CONFIG_DIR)."""
    found = is_gh_helper(value)
    if found:
        PASSED[:] = [True]
    return found


def gh_config_dir(env):
    """Return the account's gh config folder as gh finds it (GH_CONFIG_DIR, XDG_CONFIG_HOME/gh, ~/.config/gh, on
    Windows %AppData%\\GitHub CLI), from the environment given; None when it is not a folder."""
    given = env.get("GH_CONFIG_DIR")
    if given:
        return given if os.path.isdir(given) else None
    xdg = env.get("XDG_CONFIG_HOME")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    places = [os.path.join(xdg, "gh")] if xdg else []
    places.append(os.path.join(home, ".config", "gh"))
    if env.get("AppData"):
        places.append(os.path.join(env["AppData"], "GitHub CLI"))
    return next((place for place in places if os.path.isdir(place)), None)


def helper_env(env):
    """Return {GH_CONFIG_DIR: the account's gh folder} to add to a specs-repo git environment (built before its
    XDG_CONFIG_HOME is made the null device), or {} when no gh helper was passed or gh has no folder."""
    found = gh_config_dir(env) if PASSED else None
    return {"GH_CONFIG_DIR": found} if found else {}
