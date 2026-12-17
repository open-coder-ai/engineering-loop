"""The test approver's checks on paths, credentials and repositories, shared by its tool and shell rules."""
import fnmatch
import os
import re

CREDENTIALS = re.compile(
    r"(?:^|[/\s=:'\"])(?:\.ssh(?:/|$|\s|['\"])|\.git-credentials|\.netrc|_netrc|\.config/gh(?:/|$|\s|['\"])"
    r"|\.config/git/credentials|\.config/gcloud|\.aws(?:/|$|\s|['\"])|\.gnupg|\.npmrc|\.pypirc|\.docker/config\.json"
    r"|\.kube/config|\.claude/\.credentials|\.claude\.json|id_(?:rsa|dsa|ecdsa|ed25519)\b|etc/shadow"
    r"|proc/[^\s/]+/environ)")
CREDENTIAL_COMMANDS = re.compile(r"\bgh\s+auth\s+(?:token|status\b[^;&|]*--show-token)|\bgit\s+credential\b"
                                 r"|\bgit\s+config\b[^;&|]*\bcredential")
SECRET_VARIABLE = re.compile(r"\$\{?\w*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|CREDENTIAL|PRIVATE_?KEY)\w*", re.I)
UNREADABLE_REPO = re.compile(r"(?:github\.com[:/]+|(?:^|[\s'\"/])repos/|://)[^\s'\"/]*[$`%]|(?:github\.com[:/]+|"
                             r"(?:^|[\s'\"/])repos/)[^\s'\"]*[$`%]")
GITHUB_SLUG = re.compile(r"(?<!api\.)github\.com[:/]+([\w.-]+)/([\w.-]+)")
DOT_PATH = re.compile(r"(?:github\.com[:/]+|(?:^|[\s'\"/])repos/)[^\s'\"]*/\.\.(?:/|$|[\s'\"])", re.I)
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|CREDENTIAL|PRIVATE_?KEY", re.I)
CREDENTIAL_NAMES = (".ssh", ".aws", ".gnupg", ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials", ".docker",
                    ".kube", ".claude", ".claude.json", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "hosts.yml",
                    "credentials", "shadow", "environ", "gcloud")
API_SLUG = re.compile(r"(?:^|[\s'\"/])repos/([\w.-]+)/([\w.-]+)")
SLUG = re.compile(r"^[\w.-]+/[\w.-]+$")
SILENT = ("/dev/null", "/dev/stdout", "/dev/stderr")


class StartError(ValueError):
    """The approver was given no usable test root or repository list."""


def clean_slug(owner, name):
    """Return owner/name in lower case, without a .git ending."""
    name = name[:-4] if name.endswith(".git") else name
    return f"{owner}/{name}".lower()


class Config:
    """What the approver was started with: the test root, the repositories it may touch and the log file."""

    def __init__(self, test_root, repos, log_path=None):
        if not test_root or not os.path.isdir(test_root):
            raise StartError("--test-root is required and must be an existing folder")
        root = os.path.realpath(test_root)
        home = os.path.realpath(os.path.expanduser("~"))
        if root == home or home.startswith(root.rstrip(os.sep) + os.sep) or os.path.dirname(root) == root:
            raise StartError("--test-root must be a folder made for the test: not the filesystem root, a home "
                             "folder, or a folder that holds one")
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

    def inside(self, resolved):
        """Return True when a resolved path is the test root or below it."""
        return resolved == self.root or resolved.startswith(self.root + os.sep)

    def resolve(self, path):
        """Return a path's real location (~ expanded; a relative path is taken from the test root)."""
        path = os.path.expanduser(path)
        return os.path.realpath(path if os.path.isabs(path) else os.path.join(self.root, path))

    def writable(self, path):
        """Return None when a write to the path is allowed, else why not."""
        if "$" in path or "`" in path:
            return f"cannot tell where {path!r} is, so a write there is refused"
        if path in SILENT:
            return None
        resolved = self.resolve(path)
        if resolved == self.log_path:
            return "the approver's own log is not writable"
        return None if self.inside(resolved) else f"{path!r} is outside the test root"

    def repo_allowed(self, owner, name):
        """Return True when owner/name is one of the repositories named at start."""
        return clean_slug(owner, name) in self.repos

    def repo_problem(self, text):
        """Return why the text names a repository that is not listed, or None."""
        if DOT_PATH.search(text):
            return "a repository address holds a .. segment, so which repository it names cannot be read"
        if UNREADABLE_REPO.search(text):
            return "a repository address holds $, a backtick or %, so which repository it names cannot be read"
        for pattern in (GITHUB_SLUG, API_SLUG):
            for owner, name in pattern.findall(text):
                if not self.repo_allowed(owner, name):
                    return f"{owner}/{name} is not a repository this test was started with"
        return None


def credential_problem(text):
    """Return why the text reads a credential, or None."""
    if CREDENTIALS.search(text) or CREDENTIAL_COMMANDS.search(text) or SECRET_VARIABLE.search(text):
        return "it reads a credential (an ssh, git, gh, cloud or token file, a token variable or a token command)"
    return None


def glob_credential(word):
    """Return why a word with a glob in it could match a credential file or folder, or None."""
    if not re.search(r"[*?\[]", word):
        return None
    for part in word.split("/"):
        if re.search(r"[*?\[]", part) and part.strip("*?") and any(
                fnmatch.fnmatchcase(name, part) for name in CREDENTIAL_NAMES):
            return f"the pattern {part!r} can match a credential file or folder"
    return None
