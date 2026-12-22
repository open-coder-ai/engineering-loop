"""A *.pem file is judged by its content, not its name: public certificate and key blocks are no secret."""
import base64
import os
import re

from gate_base import git, names, secret_paths

PUBLIC = "CERTIFICATE|TRUSTED CERTIFICATE|X509 CRL|PUBLIC KEY|RSA PUBLIC KEY|CERTIFICATE REQUEST|DH PARAMETERS"
BLOCK = re.compile(rf"-----BEGIN ({PUBLIC})-----\n([A-Za-z0-9+/=\n]+)-----END \1-----")
PRIVATE_DER = re.compile(rb"0(?:\x81.|\x82..|.)\x02\x01", re.DOTALL)  # a sequence opening with a key's version


def public(path, content):
    """Say whether path is a .pem whose content (bytes or text; None: not read) is public blocks and nothing else."""
    if not path.lower().endswith(".pem") or content is None:
        return False
    text = (content.decode("latin-1") if isinstance(content, bytes) else content).replace("\r\n", "\n")
    blocks = BLOCK.findall(text)
    if not blocks or BLOCK.sub("", text).strip():
        return False
    try:
        ders = [base64.b64decode(body.replace("\n", ""), validate=True) for _, body in blocks]
    except ValueError:
        return False
    return all(der[:1] == b"0" and not PRIVATE_DER.match(der) for der in ders)


def all_public(path, versions):
    """Say whether a file has versions to judge and every one is public."""
    return bool(versions) and all(public(path, content) for content in versions)


def refused(paths, read):
    """Return the secret-named paths that stay refused: all but those whose versions (read(path)) are all public."""
    return [path for path in secret_paths(paths) if not all_public(path, read(path))]


def work_file(root, name):
    """Return the bytes of a regular file in the work tree, or None (a link, a folder, nothing there)."""
    path = os.path.join(root, name)
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def blob(repo, spec):
    """Return the bytes of a blob, or None when it cannot be read."""
    from guard_checks.gitchange import run_git  # here, not at the top: guard_checks imports the gate

    done = run_git(repo, "cat-file", "blob", spec, check=False)
    return done.stdout if done.returncode == 0 else None


def found_in(added, edited, versions, before):
    """Return the refused files: the added secret-named ones, and each public .pem the change stops being public."""
    return refused(added, versions) + [name for name in sorted(edited) if public(name, before(name))
                                       and not all_public(name, versions(name))]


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
    return found_in(sorted(added), changed("M") - added, held, lambda name: blob(repo, f"{tip}:{name}"))


def ranged(repo, base, head):
    """Return the secret files the commits of base..head added, judging every version they committed."""
    words = names(git(repo, "log", "--format=", "--raw", "--no-abbrev", "--diff-filter=AMR", "-M", "-m", "-z",
                      f"{base}..{head}"))
    added, versions = [], {}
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
    return found_in(list(dict.fromkeys(added)), set(versions) - set(added), lambda name: versions.get(name, []),
                    lambda name: blob(repo, f"{base}:{name}"))
