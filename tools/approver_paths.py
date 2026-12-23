"""The test approver's checks on paths, credentials and repositories, shared by its tool and shell rules."""
import fnmatch
import os
import re

CREDENTIALS = re.compile(
    r"(?:^|[/\s=:'\"])(?:\.ssh(?:/|$|\s|['\"])|\.git-credentials|\.netrc|_netrc|\.config/gh(?:/|$|\s|['\"])"
    r"|\.config/git/credentials|\.config/gcloud|\.aws(?:/|$|\s|['\"])|\.gnupg|\.npmrc|\.pypirc|\.docker/config\.json"
    r"|\.kube/config|\.claude/\.credentials|\.claude\.json|id_(?:rsa|dsa|ecdsa|ed25519)\b|etc/shadow"
    r"|proc/(?:[^\s]*/)?environ)")
CREDENTIAL_COMMANDS = re.compile(r"\bgh\s+auth\s+(?:token|status\b[^;&|]*--show-token)|\bgit\s+credential\b"
                                 r"|\bgit\s+config\b[^;&|]*\bcredential")
SECRET_VARIABLE = re.compile(r"\$\{?\w*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|CREDENTIAL|PRIVATE_?KEY)\w*", re.I)
UNREADABLE_REPO = re.compile(r"(?:github\.com\.?[:/]+|(?:^|[\s'\"/])repos/|://)[^\s'\"/]*[$`%]|(?:github\.com\.?"
                             r"[:/]+|(?:^|[\s'\"/])repos/)[^\s'\"]*[$`%]", re.I)
GITHUB_SLUG = re.compile(r"(?<!api\.)github\.com\.?[:/]+([\w.-]+)/([\w.-]+)", re.I)
REPO_BY_ID = re.compile(r"(?:^|[\s'\"/])repositories/\d", re.I)
DOT_PATH = re.compile(r"(?:github\.com\.?[:/]+|(?:^|[\s'\"/])repos/)[^\s'\"]*/\.\.(?:/|$|[\s'\"])", re.I)
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|CREDENTIAL|PRIVATE_?KEY", re.I)
CREDENTIAL_PATHS = tuple(tuple(path.split("/")) for path in (
    ".ssh", ".aws", ".aws/credentials", ".gnupg", ".config/gh", ".config/gh/hosts.yml", ".config/git/credentials",
    ".config/gcloud", ".docker", ".docker/config.json", ".kube", ".kube/config", ".netrc", "_netrc", ".git-credentials",
    ".npmrc", ".pypirc", ".claude", ".claude/.credentials.json", ".claude.json", ".credentials.json", "hosts.yml",
    "credentials", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "shadow", "environ"))
API_SLUG = re.compile(r"(?:^|[\s'\"/])repos/([\w.-]+)/([\w.-]+)", re.I)
SLUG = re.compile(r"^[\w.-]+/[\w.-]+$")
SILENT = ("/dev/null", "/dev/stdout", "/dev/stderr")
SYSTEM_FOLDERS = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/proc", "/sys", "/dev", "/boot", "/run",
                  "/var", "/opt", "/srv", "/tmp", "/home", "/mnt", "/media", "/root", "/snap", "/usr/local")
INSIDE_SYSTEM = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/proc", "/sys", "/dev", "/boot")
HOME_CREDENTIALS = (".ssh", ".aws", ".config/gh", ".gnupg", ".docker", ".kube", ".netrc", ".git-credentials",
                    ".npmrc", ".pypirc", ".claude", ".claude.json", ".config/git", ".config/gcloud")
MAX_BRACES = 64
UNKNOWN_FOLDER = "/.approver-unknown-folder"  # outside every test root: a relative path from an unknown folder


class StartError(ValueError):
    """The approver was given no usable test root or repository list."""


def slashed(path):
    """Return a path with forward slashes, as the credential and .git checks read it (unchanged off Windows)."""
    return path.replace(os.sep, "/")


def homes():
    """Return the folders ~ may stand for: Python's, and on Windows also HOME where set, which Git Bash reads."""
    found = [os.path.expanduser("~")]
    if os.name == "nt" and os.environ.get("HOME"):
        found.append(os.environ["HOME"])
    return list(dict.fromkeys(os.path.realpath(home) for home in found))


def path_readings(path):
    """Return the paths a word stands for: its braces expanded, and each ~ under Git Bash's HOME on Windows too.
    None when there are too many."""
    variants = expand_braces(path)
    if variants is None or os.name != "nt" or not os.environ.get("HOME"):
        return variants
    return variants + [os.environ["HOME"] + word[1:] for word in variants if word == "~" or word.startswith("~/")]


def clean_slug(owner, name):
    """Return owner/name in lower case, without a .git ending."""
    name = name[:-4] if name.endswith(".git") else name
    return f"{owner}/{name}".lower()


class Config:
    """What the approver was started with: the test root, the repositories it may touch and the log file."""

    def __init__(self, test_root, repos, log_path=None, workdir=None):
        if not test_root or not os.path.isdir(test_root):
            raise StartError("--test-root is required and must be an existing folder")
        root = os.path.realpath(test_root)
        if os.path.dirname(root) == root or any(
                root == home or home.startswith(root.rstrip(os.sep) + os.sep) for home in homes()):
            raise StartError("--test-root must be a folder made for the test: not the filesystem root, a home "
                             "folder, or a folder that holds one")
        if root in SYSTEM_FOLDERS or any(root == f or root.startswith(f + os.sep) for f in INSIDE_SYSTEM):
            raise StartError("--test-root must be a folder made for the test, not a system folder")
        if credential_problem(slashed(root) + "/") or any(
                root == c or root.startswith(c + os.sep) for home in homes() for c in credential_places(home)):
            raise StartError("--test-root must not be, or be inside, a credentials folder")
        slugs = [repo.strip() for part in (repos or []) for repo in part.split(",") if repo.strip()]
        if not slugs:
            raise StartError("--repo is required: name every repository the test may touch, as owner/name")
        bad = [slug for slug in slugs if not SLUG.match(slug)]
        if bad:
            raise StartError(f"--repo must be owner/name, got {bad[0]!r}")
        self.root = root
        self.repos = {clean_slug(*slug.split("/", 1)) for slug in slugs}
        self.names = {slug.split("/", 1)[1] for slug in self.repos}
        self.log_path = os.path.realpath(log_path or os.path.join(os.path.dirname(root), os.path.basename(root)
                                                                   + "-approver.jsonl"))
        if self.inside(self.log_path):
            raise StartError("--log must be outside the test root, or the agent could rewrite it")
        start = os.path.realpath(workdir or os.getcwd())  # the folder the session started in (measured: our own cwd)
        if workdir and not self.inside(start):
            raise StartError("--workdir must be inside the test root")
        self.workdir = start if self.inside(start) else self.root
        self.base = self.workdir  # where relative paths are taken from; a simple `cd` moves it within one command
        self.track_cd = False

    def inside(self, resolved):
        """Return True when a resolved path is the test root or below it."""
        return resolved == self.root or resolved.startswith(self.root + os.sep)

    def resolve(self, path):
        """Return a path's real location (~ expanded; a relative path is taken from the working folder)."""
        if os.name == "nt":  # Git Bash writes drive C: as /c/
            path = re.sub(r"^/([A-Za-z])(?:/|$)", r"\1:/", path)
        path = os.path.expanduser(path)
        if not os.path.isabs(path) and self.base is None:  # the folder is unknown (a cd that cannot be followed)
            return os.path.normpath(os.path.join(UNKNOWN_FOLDER, path))
        return os.path.realpath(path if os.path.isabs(path) else os.path.join(self.base, path))

    def writable(self, path, git=True):
        """Return None when a write to the path is allowed, else why not (git: also refuse .git/ and gh config)."""
        if "$" in path or "`" in path:
            return f"cannot tell where {path!r} is, so a write there is refused"
        if path in SILENT:
            return None
        if re.match(r"^~[^/]", path):
            return f"{path!r} names another or a remembered folder, so where it is cannot be read"
        variants = path_readings(path)
        if variants is None:
            return f"{path!r} expands to too many paths to judge"
        for variant in variants:
            resolved = self.resolve(variant)
            if resolved == self.log_path:
                return "the approver's own log is not writable"
            if not self.inside(resolved):
                return f"{path!r} is outside the test root"
            parts = resolved[len(self.root):].split(os.sep)
            if git and (".git" in parts or ".gitconfig" in parts or parts[-2:] == [".config", "gh"]
                        or ".config/gh/" in slashed(resolved)
                        or (parts[-1] == "config" and looks_like_git_dir(resolved))):
                return f"{path!r} is inside .git/ or is a git dir's config file, which a write must not change"
        return None

    def in_git(self, path):
        """Return True when the path is, or is inside, a .git folder (a shell that cd'd there would write config)."""
        for variant in expand_braces(path) or [path]:
            resolved = self.resolve(variant)
            parts = (resolved[len(self.root):] if self.inside(resolved) else resolved).split(os.sep)
            if ".git" in parts:
                return True
        return False

    def search_problem(self, path):
        """Return why reading or searching this path would reach credentials (a folder that holds them too)."""
        for variant in path_readings(path) or [path]:
            resolved = self.resolve(variant)
            why = credential_problem(slashed(resolved) + "/")
            if why:
                return why
            if any(place == resolved or place.startswith(resolved.rstrip(os.sep) + os.sep)
                   for home in homes() for place in credential_places(home)):
                return "it covers a folder that holds credentials"
        return None

    def repo_allowed(self, owner, name):
        """Return True when owner/name is one of the repositories named at start."""
        return clean_slug(owner, name) in self.repos

    def repo_problem(self, text):
        """Return why the text names a repository that is not listed, or None."""
        if DOT_PATH.search(text):
            return "a repository address holds a .. segment, so which repository it names cannot be read"
        if REPO_BY_ID.search(text):
            return "a repository addressed by its number cannot be matched to the list"
        if UNREADABLE_REPO.search(text):
            return "a repository address holds $, a backtick or %, so which repository it names cannot be read"
        for pattern in (GITHUB_SLUG, API_SLUG):
            for owner, name in pattern.findall(text):
                if not self.repo_allowed(owner, name):
                    return f"{owner}/{name} is not a repository this test was started with"
        return None


def looks_like_git_dir(config_path):
    """Return True when the folder holding this path has HEAD and objects/ (a git dir, bare or not)."""
    folder = os.path.dirname(config_path)
    return os.path.isfile(os.path.join(folder, "HEAD")) and os.path.isdir(os.path.join(folder, "objects"))


def credential_places(home):
    """Return the credential files and folders under a home folder."""
    return [os.path.normpath(os.path.join(home, place)) for place in HOME_CREDENTIALS]


def expand_braces(word, limit=MAX_BRACES):
    """Return the paths a word with {a,b} braces stands for (nested ones too), or None when there are too many."""
    found, queue = [], [word]
    while queue:
        item = queue.pop()
        match = re.search(r"\{([^{}]*,[^{}]*)\}|\{(-?\d+)\.\.(-?\d+)\}", item)
        if not match:
            found.append(item)
        elif match.group(1) is not None:
            queue += [item[:match.start()] + part + item[match.end():] for part in match.group(1).split(",")]
        else:
            low, high = int(match.group(2)), int(match.group(3))
            if abs(high - low) > limit:
                return None
            queue += [item[:match.start()] + str(n) + item[match.end():]
                      for n in range(min(low, high), max(low, high) + 1)]
        if len(found) + len(queue) > limit:
            return None
    return found


def credential_problem(text):
    """Return why the text reads a credential, or None. Paths are normalized first (//, /./, .., braces, ~)."""
    if CREDENTIAL_COMMANDS.search(text) or SECRET_VARIABLE.search(text) or "${!" in text:
        return "it reads a credential (a token command or variable, or an indirect variable)"
    seen = [text]
    for token in re.split(r"\s+", text):
        token = token.strip("'\"")
        if "/" in token or token.startswith("~") or (os.sep == "\\" and re.match(r"[A-Za-z]:|\\\\", token)):
            for variant in expand_braces(token) or [token]:
                seen.append(" " + slashed(os.path.normpath(os.path.expanduser(variant))))
    if any(CREDENTIALS.search(item) or CREDENTIALS.search(item.lower()) for item in seen):
        return "it reads a credential (an ssh, git, gh, cloud or token file or folder)"
    return None


def glob_credential(word):
    """Return why a word with a glob in it could match a credential file or folder, or None.

    The word's parts are matched against each credential path part by part (a folder part too), at any depth: so
    ~/.config/g?/hosts.yml and ~/.config/*/hosts.yml are caught, and a prefix such as ~/.config/g? is, since it can
    name the folder.
    """
    if not re.search(r"[*?\[]", word) or not ("/" in word or word.startswith((".", "~"))):
        return None  # a bare pattern like h* in the test root cannot reach a credential
    parts = [part for part in word.split("/") if part not in ("", ".", "~")]
    for credential in CREDENTIAL_PATHS:
        for start in range(len(parts)):
            length = min(len(credential), len(parts) - start)
            window = parts[start:start + length]
            if (length == len(credential) or start + length == len(parts)) and any(
                    re.search(r"[*?\[]", part) for part in window) and (
                    len(credential) > 1 or window[0].strip("*?")) and all(
                    fnmatch.fnmatchcase(credential[k], window[k])  # a shell glob never matches a leading dot by itself
                    and (window[k].startswith(".") or not credential[k].startswith(".")) for k in range(length)):
                return f"the pattern {word!r} can match the credential path {'/'.join(credential)}"
    return None
