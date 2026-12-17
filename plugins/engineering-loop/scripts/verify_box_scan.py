"""The verify box's policy, secret look and grants: what the box reads, runs and keeps out."""
import json
import os
import re
import stat
import subprocess
import tempfile

import loop_paths
from verify_box_sys import READ, READ_FILE, handled

POLICY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_box.json")
PREFIX = "verify box: "


class Unsafe(Exception):
    """The box would grant a listed secret folder: it does not start (cannot check)."""



def load_policy(path=None):
    """Return the policy file's data (verify_box.json unless another path is given)."""
    with open(path or POLICY, encoding="utf-8") as handle:
        return json.load(handle)


def inside(path, folder):
    """Say whether path is folder or lies under it (both resolved)."""
    common = os.path.commonpath([path, folder])
    return os.path.normcase(common) == os.path.normcase(folder)  # on Windows / and \\ are one


def check_places(checkout, temp, home, secrets):
    """Raise Unsafe when the checkout or the temp folder is, holds or lies in a listed secret, or the temp folder
    lies in a hidden folder of the home folder (both resolved)."""
    if inside(temp, home) and temp != home and os.path.relpath(temp, home).startswith("."):
        raise Unsafe(f"the temp folder {temp} lies in a hidden folder of the home folder, where tools keep credentials")
    for folder in (checkout, temp):
        for secret in secrets if not inside(home, folder) else ():  # a home inside it: refusal() says not available
            if inside(secret, folder) or inside(folder, secret):
                raise Unsafe(f"{folder} holds or lies in the secret {secret}, and the box would grant it")


SCAN_DEPTH, SCAN_ENTRIES = 4, 2000  # how deep and how many entries a PATH folder is looked through for secrets
SECRET_LIKE = ("cred", "token", "secret", "passw", "apikey", "api_key")  # in a file name: a secret, unless a program
SECRET_PARTS = {"secret", "secrets", "cred", "creds", "credential", "credentials", "token", "tokens", "password",
                "passwords", "passwd", "passphrase", "apikey"}  # a folder name counts only as whole words of these
KEY_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore")
SCRIPT_START = re.compile(rb"#![ \t]*/[\w.+-]")  # a script: the interpreter is a path


def starts_like_program(head):
    """Say whether the first bytes are a script's #! line with an interpreter path or a valid ELF or Mach-O header."""
    if SCRIPT_START.match(head):
        return True
    if head[:4] == b"\x7fELF":
        return len(head) >= 7 and head[4] in (1, 2) and head[5] in (1, 2) and head[6] == 1  # class, data, version
    return head[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf")


def is_program(path):
    """Say whether a file, or the file a link points to, starts like a program: 16 bytes read without blocking."""
    try:
        handle = os.open(os.path.realpath(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        return stat.S_ISREG(os.fstat(handle).st_mode) and starts_like_program(os.read(handle, 16))
    except OSError:
        return False
    finally:
        os.close(handle)


def secret_like(name, isdir):
    """Say whether a name looks like a secret: a folder by whole words (jsonwebtoken is no hit), a file by any part."""
    low = name.lower()
    if isdir:
        return any(part in SECRET_PARTS for part in re.split(r"[^a-z0-9]+", low))
    return any(word in low for word in SECRET_LIKE)


def holds_secret(folder, words, names, depth=SCAN_DEPTH):
    """Return what in folder looks like a secret, else "". Looked through to a depth and SCAN_ENTRIES entries, whatever
    the execute bits: an entry denied() refuses, a .env file, a key file (by suffix), a folder or a file that is no
    program (a script or binary) with a secret-like word in its name; or too much to look through (more entries, or a
    folder deeper than the depth)."""
    left = SCAN_ENTRIES
    pending = [(folder, depth)]
    while pending:
        here, level = pending.pop()
        try:
            with os.scandir(here) as found:
                entries = []
                for entry in found:
                    left -= 1
                    if left < 0:
                        return f"more than {SCAN_ENTRIES} entries to look through"
                    entries.append(entry)
        except OSError as error:
            return f"{here} cannot be read ({error.strerror})"
        for entry in entries:
            low = entry.name.lower()
            path = os.path.join(here, entry.name)
            if (low in names or low.lstrip(".") in words or low == ".env" or low.startswith(".env.")
                    or low.endswith(KEY_SUFFIXES)):
                return path
            isdir = entry.is_dir(follow_symlinks=False)
            if secret_like(entry.name, isdir) and (isdir or not is_program(path)):
                return path
            if isdir:
                if level <= 1:
                    return f"{path} lies deeper than {SCAN_DEPTH} levels"
                pending.append((path, level - 1))
    return ""


def path_folders(home, secrets, path_env, words, names, granted=()):
    """Return (folders, notes) for PATH (a string): the folders below the home folder, and a python venv's bin folder
    and root wherever they are, that the box may read and run from, and one note for each it will not (a listed
    secret in it or around it, a secret-like entry in it). A folder the policy already grants (granted) is left
    to it."""
    found, notes = [], []
    parents = {os.path.dirname(secret) for secret in secrets if os.path.dirname(secret) != home}
    for entry in path_env.split(os.pathsep):
        folder = os.path.realpath(entry) if os.path.isabs(entry) else ""
        if not (folder and folder != home and os.path.isdir(folder)) or folder in found:
            continue
        root = venv_root(folder, home, secrets)  # a venv's own folders are granted wherever the loop home is
        if not (inside(folder, home) or root):
            continue
        if any(inside(folder, base) for base in granted):
            continue
        why = ""
        if any(inside(secret, folder) or inside(folder, secret) for secret in secrets):
            why = "it is or holds a listed secret"
        elif any(inside(folder, parent) for parent in parents):
            why = "it lies in a folder that holds credentials"
        else:
            hit = holds_secret(folder, words, names)
            why = f"it holds {shown(hit, home) if hit.startswith(os.sep) else hit}" if hit else ""
        if why:
            notes.append(f"{PREFIX}PATH folder {shown(folder, home)} is not granted ({why}): a program in it will not "
                         "run in the box")
        else:
            found.append(folder)
            if root and root not in found:
                found.append(root)  # a venv's python reads pyvenv.cfg and lib/ beside its bin folder
    return found, notes


VENV_NAMES = {"bin", "lib", "lib64", "include", "share", "scripts", "pyvenv.cfg", ".gitignore", ".loop-toolchain.json"}


def venv_root(folder, home, secrets):
    """Return the python venv folder whose bin folder is `folder`, else "": a pyvenv.cfg beside it, never the home
    folder itself, holding nothing but the names a venv makes and no listed secret. Its packages are not looked
    through (a venv holds thousands of files): the box reads them, and writes nothing there."""
    root = os.path.dirname(folder)
    if os.path.basename(folder).lower() not in ("bin", "scripts") or inside(home, root):
        return ""
    if any(inside(secret, root) or inside(root, secret) for secret in secrets):
        return ""
    try:
        names = {name.lower() for name in os.listdir(root)}
    except OSError:
        return ""
    return root if "pyvenv.cfg" in names and names <= VENV_NAMES else ""


def grants(checkout, policy, home, version, git=None, temp=None, path_dirs=(), files=()):
    """Return [(folder, rights)] for the folders that exist: system and cache folders, then checkout, temp and /dev.

    A cache folder that resolves to one holding a listed secret, or into one, is left out (a link can point anywhere).
    The temp folder is the system's unless one is given (the box gives its own, made in it). The path_dirs (the
    vetted PATH folders under the home folder, from path_folders) are read and run from; the files (venv_configs)
    are read, each alone.
    """
    everything = handled(version)
    secrets = [os.path.realpath(os.path.join(home, path)) for path in policy["secrets"]]
    found = [(entry["path"], READ) for entry in policy["system_read"]]
    for key, rights in (("home_read", READ), ("home_write", everything)):
        for entry in policy[key]:
            path = os.path.realpath(os.path.join(home, entry["path"]))
            if not any(inside(secret, path) or inside(path, secret) for secret in secrets):
                found.append((path, rights))
    if git is None:
        git = git_files(checkout, home, secrets, policy["secret_words"], policy["secret_names"])[0]
    found += [(folder, READ) for folder in git + list(path_dirs)] + [(path, READ_FILE) for path in files]
    temp = os.path.realpath(temp or tempfile.gettempdir())
    check_places(os.path.realpath(checkout), temp, home, secrets)
    found += [(os.path.realpath(checkout), everything), (temp, everything), ("/dev", everything)]
    return [(os.path.realpath(path), rights) for path, rights in found if os.path.exists(path)]


def git_output(checkout, *args):
    """Return the output of a git config call made in the checkout, before the box is on ("" without git)."""
    try:
        done = loop_paths.run_in(checkout, ["config", "--global", "--includes", *args], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return ""
    return done.stdout if done.returncode == 0 else ""


def denied(path, home, secrets, words, names=()):
    """Say whether a resolved path is, holds or lies in a listed secret, or a part of it is one: a whole word
    (token, credential, secret and their plurals, a leading dot ignored) or a known secret file name. Parts are
    judged below the home folder only: the home folder's own name never counts."""
    if any(inside(path, secret) or inside(secret, path) for secret in secrets):
        return True
    below = os.path.relpath(path, home) if inside(path, home) and path != home else path
    return any(part.lower() in names or part.lower().lstrip(".") in words for part in below.split(os.sep))


def git_files(checkout, home, secrets, words, names=()):
    """Return (granted, denied): the paths git reads at its global level, found before the box is on.

    The global config files (an include, XDG_CONFIG_HOME and a preset GIT_CONFIG_GLOBAL too), the files an include
    or includeIf names (whether its condition holds here or not), the global ignore and attributes files (named or at
    their default place) and the hooks folder, each resolved. Granted read-only; one denied() refuses stays unreadable
    and git stops on it as on any unreadable file.
    """
    named = [item[5:] for item in git_output(checkout, "--show-origin", "-z", "--list").split("\0")
             if item.startswith("file:")]
    for entry in git_output(checkout, "--path", "--get-regexp", r"^include(if\..*)?\.path$").splitlines():
        value = entry.split(" ", 1)[1] if " " in entry else ""
        named.append(value if os.path.isabs(value) else os.path.join(home, value))
    for key in ("core.excludesFile", "core.attributesFile", "core.hooksPath"):
        value = git_output(checkout, "--path", "--get", key).strip()
        if value and os.path.isabs(value):
            named.append(value)
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    named += [os.path.join(config, "git", name) for name in ("config", "ignore", "attributes")]
    granted, refused = [], []
    for path in dict.fromkeys(os.path.realpath(path) for path in named if path):
        if os.path.exists(path):
            (refused if denied(path, home, secrets, words, names) else granted).append(path)
    return granted, refused


def shown(path, home):
    """Return a path as the line shows it: ~/ for the home folder."""
    return "~/" + os.path.relpath(path, home) if inside(path, home) and path != home else path
