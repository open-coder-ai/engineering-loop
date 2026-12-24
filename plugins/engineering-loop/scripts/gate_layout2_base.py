"""Shared names of gate_layout2: the layout-2 constants, path helpers, grant folder and word parsing (H5 split)."""
import os
import re

import gate_folders
import gate_trust
import loop_paths
import person_step
from gate_once import resolved  # gate_layout2 takes it from here


WORK = "work"  # <loop home>/work/<project>/<feature>/: a feature session's own checkout
STATE = ("status.json", "status.md", "approval.json", "tests-lock.json")
FEATURE_STATE = ("item.json", "approval.json", "tests-lock.json")
SPLIT_SETTINGS = "engineering-loop.md"
OTHER_FILES = ("result.json", "plan.md", "verify.md", "spec.md", "feature.md", "claim")  # a feature's, named on top
GRANT_REFUSAL = ("loop settings: {place} holds the grants a person gives at the app's permission prompt, one file for "
                 "each command line; only the plugin's hook writes them and only the step that was allowed reads "
                 "one, no session does ({how}).")
REACH_REFUSAL = ("a feature session works only in its own checkout: {word} is in {other}, another feature's work "
                 "folder under {work} ({how}).")
BUILT = re.compile(r"\$|`")


def same(first, second):
    """Say whether two resolved paths are one, as the file system matches them."""
    return os.path.normcase(first) == os.path.normcase(second)


def inside(path, folder):
    """Say whether a resolved path is the folder or in it."""
    path, folder = os.path.normcase(path), os.path.normcase(folder).rstrip(os.sep)
    return path == folder or path.startswith(folder + os.sep)


def grant_folder():
    """Return the resolved path of the folder of per-line grants, where the steps read them (person_step.home)."""
    return resolved(os.path.join(person_step.home(), person_step.GRANT_DIR))


def in_grants(path):
    """Say whether a resolved path is the grant folder or a file or folder in it."""
    return inside(path, grant_folder())


def grant_refusal(path, how):
    """Return the refusal for a write to the grant folder or a file in it, as a list."""
    return [GRANT_REFUSAL.format(place=person_step.GRANT_DIR + "/", how=how)] if in_grants(path) else []


def grant_ids():
    """Return the (device, inode) of each file in the grant folder, to catch a hard link to one."""
    found = set()
    try:
        for name in os.listdir(grant_folder()):
            stat = os.stat(os.path.join(grant_folder(), name))
            found.add((stat.st_dev, stat.st_ino))
    except OSError:
        pass
    return found


def quoted(text):
    """Return the quoted strings and bare words of a command text, a string read again for what it holds."""
    found, pending = [], [text]
    while pending and len(found) < 2000:
        for single, double, bare in gate_trust.WORD.findall(pending.pop()):
            word = (single or double or bare).strip()
            if single or double:
                pending.append(word)
            if word and len(word) < 4096 and "\0" not in word:
                found.append(word.lstrip("+<>|&").strip())
    return list(dict.fromkeys(found))


def anchors():
    """Return the resolved places the rules guard that a glob too large to read may reach: the loop's homes, the grant
    folder, the folder of feature checkouts and the specs repos."""
    return [*homes(), grant_folder(), work_folder(), *gate_folders.known_specs()]


def spelled(part):
    """Return the paths a word may spell besides itself: a file:// URL's path, an @path of curl's -d, -F and -T."""
    found = []
    for form in dict.fromkeys([part, re.sub(r"^file://(?:localhost)?", "", part, flags=re.IGNORECASE)]):
        form = form.lstrip("@")
        found += [form, form.split(";")[0].split(",")[0]]
    return [word for word in dict.fromkeys(found) if word]


def names_only(tokens):
    """Say whether a simple command only looks at names (cd, ls...), or is a whole command line (no one command)."""
    return not tokens or program_of(tokens) in SAFE_HOME_PROGRAMS


def program_of(tokens):
    """Return the lower-cased program name of a simple command, without its folder or .exe."""
    return re.sub(r"\.exe$", "", re.split(r"[/\\]", tokens[0])[-1].lower()) if tokens else ""


def own_root(start=None):
    """Return the production repo a feature session works in: the app's project folder, else where it began."""
    place = os.environ.get("CLAUDE_PROJECT_DIR") or start
    return loop_paths.production_root(place) if place and os.path.isdir(place) else None


def work_folder():
    """Return the resolved folder the loop keeps its feature checkouts in."""
    return resolved(os.path.join(loop_paths.home(), WORK))


SAFE_HOME_PROGRAMS = frozenset({"cd", "pushd", "popd", "ls", "pwd", "echo", "printf", "stat", "test", "[", "[[",
                                "dirname", "basename", "realpath", "readlink", "which", "type", "command", "df", "du",
                                "true", "false", "mkdir", "touch", "git", "gh"})
LAUNCHERS = frozenset({"chroot", "unshare", "nsenter", "env", "strace", "ltrace", "setpriv", "runuser", "nohup", "nice",
                       "time", "timeout", "stdbuf", "ionice", "prlimit", "setsid", "sudo", "exec", "xargs", "parallel"})


def homes():
    """Return the resolved folders the loop's home may be: where the steps read grants, and the settings' own."""
    return {resolved(person_step.home()), resolved(loop_paths.home())}
