"""Judge by its content a file whose name alone does not show that it is a secret (secret_files.json, by_content)."""
import fnmatch
import json
import os
import re
import stat

from gate_base import SECRET_FILES, git, names, secret_paths
from guard_checks.base import ChangedFile

MAX_BYTES = 1024 * 1024
PUBLIC_BLOCKS = ("CERTIFICATE", "TRUSTED CERTIFICATE", "X509 CRL", "PUBLIC KEY", "RSA PUBLIC KEY",
                 "CERTIFICATE REQUEST", "DH PARAMETERS")
BEGIN = re.compile(r"^-----BEGIN ([A-Z0-9 ]+)-----$")
BASE64 = re.compile(r"^[A-Za-z0-9+/=]+$")
LOCALE = re.compile(r"^[a-z]{2}(?:[-_](?:[a-z]{2}|\d{3}))?\.[a-z]+$")  # en.key, pt-BR.key
ENTRY = re.compile(r"""^\s*([A-Za-z_][\w.\-]*|"[^"]+")\s*[=:]\s*(\S.*?)\s*$""")
ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_]\w*)=(.*)$")
SECRET_NAME = re.compile(r"pass|pwd|secret|token|key|credential|auth|salt|private|cookie|session", re.IGNORECASE)
PLACEHOLDER = re.compile(r"test|dummy|fake|example|sample|change[-_]?me|placeholder|mock|xxx|not[-_]a|localhost",
                         re.IGNORECASE)
HARMLESS_VALUE = re.compile(r"^(?:|true|false|yes|no|none|null|\d{1,6}|<[^<>]*>|\$\{?\w+\}?)$", re.IGNORECASE)
URL_PASSWORD = re.compile(r"://[^/@\s]*:([^/@\s]+)@([^/:?#\s]+)")
LOCAL_HOST = re.compile(r"^(?:[A-Za-z][\w-]*|127\.0\.0\.1|0\.0\.0\.0)$")  # localhost, or a name with no dot
RUN = re.compile(r"[A-Za-z0-9+=]{16,}")


def kind_of(path):
    """Return how a path's content is judged (pem, strings or env), or None when the name alone decides."""
    with open(SECRET_FILES, encoding="utf-8") as handle:
        listed = json.load(handle).get("by_content", {})
    name = path.rsplit("/", 1)[-1].lower()
    for kind, patterns in listed.items():
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            return None if kind == "strings" and not LOCALE.match(name) else kind
    return None


def opaque(value):
    """Say whether a value holds a long run that reads as a key, not as words."""
    return any(len(run) >= 32 or re.search(r"[A-Za-z]", run) and re.search(r"\d", run) for run in RUN.findall(value))


def public_pem(lines):
    """Say whether the text is public PEM blocks only, with nothing but openssl's header lines between them."""
    inside, blocks = None, 0
    for line in (line.strip() for line in lines):
        if inside:
            if line == f"-----END {inside}-----":
                inside, blocks = None, blocks + 1
            elif not BASE64.match(line):
                return False
        elif found := BEGIN.match(line):
            inside = found.group(1)
            if inside not in PUBLIC_BLOCKS:
                return False
        elif line and not line.startswith(("#", "subject=", "issuer=")):
            return False
    return blocks > 0 and inside is None


def translations(lines):
    """Say whether every line is a comment or a `name = words` entry, as in a locale's string table."""
    entries = 0
    for line in lines:
        if not line.strip() or line.lstrip().startswith(("#", "!", ";")):
            continue
        found = ENTRY.match(line)
        if not found or opaque(found.group(2)):
            return False
        if SECRET_NAME.search(found.group(1)) and re.search(r"\d", found.group(2)):
            return False
        entries += 1
    return entries > 0


def test_values(lines):
    """Say whether a dotenv file holds only settings and made-up values."""
    for line in (line.strip() for line in lines):
        if not line or line.startswith("#"):
            continue
        found = ASSIGNMENT.match(line)
        if not found:
            return False
        value = found.group(2).strip()
        quoted = len(value) > 1 and value[0] == value[-1] and value[0] in "\"'"
        value = value[1:-1] if quoted else re.split(r"\s+#", value)[0]
        password = URL_PASSWORD.search(value)
        if password and not (PLACEHOLDER.search(password.group(1)) or LOCAL_HOST.match(password.group(2))):
            return False
        if opaque(value):
            return False
        if SECRET_NAME.search(found.group(1)) and not (
                HARMLESS_VALUE.match(value) or PLACEHOLDER.search(value) or "://" in value):
            return False
    return True


JUDGES = {"pem": public_pem, "strings": translations, "env": test_values}


def harmless(path, content):
    """Say whether this content (bytes or text; None: not read) shows that the file at path holds no secret."""
    from guard_checks.secrets import secret_lines  # here, not at the top: it imports this module

    kind = kind_of(path)
    if kind is None or content is None or len(content) > MAX_BYTES:
        return False
    try:
        text = content.decode("utf-8") if isinstance(content, bytes) else content
    except UnicodeDecodeError:
        return False
    if "\0" in text or "\ufffd" in text or "PRIVATE KEY" in text or secret_lines(ChangedFile(path, None, text)):
        return False
    return JUDGES[kind](text.splitlines())


def refused(paths, read):
    """Return the secret-named paths that stay refused: every one whose versions (read(path)) are not all harmless."""
    found = []
    for path in secret_paths(paths):
        versions = read(path) if kind_of(path) else []
        if not versions or not all(harmless(path, content) for content in versions):
            found.append(path)
    return found


def work_file(root, path):
    """Return the bytes of a regular file in the work tree, or None (a link, a folder, nothing there)."""
    full = os.path.join(root, path)
    try:
        if not stat.S_ISREG(os.lstat(full).st_mode):
            return None
        with open(full, "rb") as handle:
            return handle.read(MAX_BYTES + 1)
    except OSError:
        return None


def blob(repo, spec):
    """Return the bytes of a blob, or None when it cannot be read."""
    from guard_checks.gitchange import run_git  # here, not at the top: guard_checks imports the gate

    done = run_git(repo, "cat-file", "blob", spec, check=False)
    return done.stdout if done.returncode == 0 else None


def turned_secret(edited, versions, before):
    """Return the edited files whose content was harmless (by_content) and now is not."""
    return [name for name in secret_paths(sorted(edited)) if harmless(name, before(name))
            and not all(harmless(name, content) for content in versions(name))]


def pending(repo):
    """Return the secret files the index or the work tree would add to HEAD."""
    tip = "HEAD" if git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False) else \
        (git(repo, "hash-object", "-t", "tree", "/dev/null") or "").strip()

    def changed(kinds):
        """Return the names the index or the work tree changes against the tip, by git's change letters."""
        flags = ("--name-only", f"--diff-filter={kinds}", "-M", "-z")
        return set(names(git(repo, "diff", "--cached", *flags))) | set(names(git(repo, "diff", tip, *flags)))

    def held(name):
        """Return what the index and the work tree hold at a name."""
        entry = (git(repo, "--literal-pathspecs", "ls-files", "-s", "--", name) or "").split(" ")
        found = [blob(repo, entry[1]) if entry[0].startswith("100") else None] if len(entry) > 1 else []
        return found + ([work_file(repo, name)] if os.path.lexists(os.path.join(repo, name)) else [])

    added = changed("AR")
    return refused(sorted(added), held) + turned_secret(changed("M") - added, held,
                                                        lambda name: blob(repo, f"{tip}:{name}"))


def ranged(repo, base, head):
    """Return the secret files the commits of base..head added, judging every version they committed."""
    log = git(repo, "log", "--format=", "--raw", "--no-abbrev", "--diff-filter=AMR", "-M", "-m", "-z",
              f"{base}..{head}")
    added, versions, words = [], {}, names(log)
    while words:
        _, mode, _, new, kind = words.pop(0).lstrip("\n:").split(" ")
        name = words.pop(0)
        if kind.startswith("R"):
            name = words.pop(0)
        if not secret_paths([name]):
            continue
        if not kind.startswith("M"):
            added.append(name)
        versions.setdefault(name, []).append(blob(repo, new) if mode.startswith("100") else None)
    added = list(dict.fromkeys(added))
    return refused(added, lambda name: versions.get(name, [])) + turned_secret(
        set(versions) - set(added), versions.get, lambda name: blob(repo, f"{base}:{name}"))
