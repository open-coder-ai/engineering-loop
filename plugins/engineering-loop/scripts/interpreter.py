"""Name the python command that starts here: python3, python or `py -3` (the first that runs, 3.9 or later)."""
import os
import re
import shlex
import shutil
import subprocess
import sys

CANDIDATES = (("python3",), ("python",), ("py", "-3"))
PLAIN = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")  # a word no shell reads
EXPANDS = frozenset('"$`!')  # what a double-quoted word still expands or ends at
FLOOR = (3, 9)
CHECK = f"import sys; sys.exit(0 if sys.version_info >= {FLOOR} else 1)"


def same_file(one, other):
    """Say whether two paths name one file or folder."""
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


IMAGES = (".com", ".exe")  # Windows: what subprocess starts as given; a .cmd or .bat goes to cmd.exe, by its own name


def find(name, outside=(), images=False):
    """Return the full path of a program in an absolute folder of PATH, else None. Never the current folder or a
    relative entry: Windows' own search looks in the current folder first, and a hook's is the person's project. A
    program in a folder of `outside`, or a link that leads into one, is passed over. With `images`, on Windows only a
    program of IMAGES counts."""
    suffixes = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if os.name == "nt" else [""]
    if images and os.name == "nt":
        suffixes = [suffix for suffix in suffixes if suffix.lower() in IMAGES]
    for folder in folders(os.environ.get("PATH", os.defpath)):
        if same_file(folder, os.getcwd()):
            continue
        for suffix in suffixes:
            path = os.path.join(folder, name + suffix)
            if os.path.isfile(path) and os.access(path, os.X_OK) \
                    and not any(inside(root, one) for root in outside for one in (folder, path)):
                return path
    return None


def folders(path):
    """Return the absolute folders of a PATH value, in order: no empty or relative entry."""
    found = []
    for entry in path.split(os.pathsep):
        folder = entry.strip('"') if os.name == "nt" else entry
        if os.path.isabs(folder) and (os.sep == "/" or os.path.splitdrive(folder)[0]):  # not `\bin`, no drive
            found.append(folder)
    return found


def inside(root, path):
    """Say whether a path is a folder or lies in it (real paths)."""
    root, path = (os.path.normcase(os.path.realpath(one)) for one in (root, path))
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def project_roots(*named):
    """Return the folders whose programs are the project's: the current folder, the one the agent's client names, each
    folder named, and the top of the work tree each is in. The person's home folder, or one above it, is none of them:
    a repository of dotfiles there does not make the person's own programs a project's."""
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    found = []
    for start in (os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"), *named):
        if not start:
            continue
        folder = top = os.path.realpath(start)
        while not os.path.exists(os.path.join(top, ".git")) and os.path.dirname(top) != top:
            top = os.path.dirname(top)
        for root in (folder, top if os.path.exists(os.path.join(top, ".git")) else folder):
            if root not in found and not (home and inside(root, home)):
                found.append(root)
    return found


FOUND = {}  # (name, PATH, the project's folders, images) -> the path, one process's answer


def tool(name, *named, images=False):
    """Return the full path of git or gh that is not the project's (project_roots, with any folder the command acts
    in), or raise FileNotFoundError with the one sentence that says so."""
    roots = tuple(project_roots(*named))
    key = (name, os.environ.get("PATH"), os.environ.get("PATHEXT"), roots, images)
    if key not in FOUND or not os.path.isfile(FOUND[key]):
        found = find(name, roots, images)
        if not found:
            raise FileNotFoundError(f"{name} was not found in an absolute folder of PATH outside this project: "
                                    f"install {name}, then open a new terminal")
        FOUND[key] = found
    return FOUND[key]


def present(name):
    """Return tool(name), or None where there is none."""
    try:
        return tool(name)
    except FileNotFoundError:
        return None


def started(argv):
    """Return what subprocess is to start for a command (its `executable`): the full path of git or gh when the first
    word is that bare name, else None (the first word as written). The command itself stays as it is. On Windows only
    git.exe or gh.exe, what a bare name reaches: a launcher is started by giving its full path as the first word."""
    word = argv[0] if argv and not isinstance(argv, str) else None
    if word not in ("git", "gh"):
        return None
    at = argv.index("-C") + 1 if "-C" in argv else 0
    return tool(word, *([argv[at]] if 0 < at < len(argv) else []), images=True)


NPM_CLAUDE = ("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")  # beside npm's claude.cmd


def agent_image(argv, *named, windows=None):
    """Return what subprocess is to start for an agent command (its `executable`), else None (the first word as
    written). On Windows, where the bare name `claude` is found as claude.cmd, that is the claude.exe of the npm
    package beside it: a bare name reaches only an .exe, and no cmd.exe is started. A launcher or program that is the
    project's (project_roots) is not taken."""
    if not (os.name == "nt" if windows is None else windows) or not argv or argv[0] != "claude":
        return None
    found = shutil.which("claude")
    if not found or not found.lower().endswith(".cmd"):
        return None
    image = os.path.join(os.path.dirname(found), *NPM_CLAUDE)
    roots = project_roots(*named)
    if not os.path.isfile(image) or any(inside(root, path) for root in roots for path in (found, image)):
        return None
    return image


def clean_path():
    """Return PATH with only the absolute folders outside the project: what a program that git starts by name
    searches."""
    roots = project_roots()
    return os.pathsep.join(folder for folder in folders(os.environ.get("PATH", os.defpath))
                           if not any(inside(root, folder) for root in roots))


def runs(words):
    """Return True when the command words start an interpreter at the floor version or later. The program is the one
    find() gives, started by that path; the interpreter already running answers for itself."""
    found = find(words[0])
    if not found:
        return False
    if same_file(found, sys.executable):
        return sys.version_info >= FLOOR
    try:
        argv = [found, *words[1:], "-c", CHECK]
        return subprocess.run(argv, capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def words():
    """Return the command words of the first candidate that runs, else this process's own interpreter."""
    for candidate in CANDIDATES:
        if runs(candidate):
            return list(candidate)
    return [sys.executable or "python3"]


def path_word(path, windows=None):
    """Return a path as one word of a printed command. On Windows: forward slashes, and double quotes where it needs
    any, which cmd, PowerShell and Git Bash all read; shlex.quote elsewhere, and for what a double quote expands."""
    if os.name == "nt" if windows is None else windows:
        path = path.replace("\\", "/")
        if not PLAIN.fullmatch(path) and not EXPANDS.intersection(path):
            return f'"{path}"'
    return shlex.quote(path)


def command():
    """Return words() as text, for a message or a command line a person or agent runs."""
    return " ".join(path_word(word) for word in words())


def script_command(script, *rest):
    """Return the line that runs a plugin script by its path; the words after it are written as given."""
    return " ".join([command(), path_word(script), *rest])
